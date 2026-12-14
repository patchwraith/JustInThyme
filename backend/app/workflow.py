"""One resumable recipe workflow per session. Only plain data enters checkpoints."""

from datetime import date
from typing import TypedDict
from uuid import uuid4

import psycopg
from langchain.tools import tool
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from . import llm
from .database.connection import checkpoint_url
from .database.pantry import list_items
from .database.recipes import save_recipes as persist_recipes
from .database.sessions import Session
from .recipe_validation import NO_PRIORITY_MESSAGE, is_due_soon, validate_recipes
from .schemas.pantry import PantryItem, PantryItemInput, PantryPatch
from .schemas.workflow import Confirmation, Question, WorkflowResult
from .shelf_life import LookupUnavailable, get_shelf_life
from .tools import PantryTools


class Conflict(Exception):
    """A confirmation no longer matches the current session."""


class GenerationFailed(Exception):
    """A model or tool error, distinct from a pantry with no workable recipes."""


class State(TypedDict, total=False):
    skipped: list[int]
    question: dict | None
    answer: dict | None
    result: dict | None


def notices(items: list[PantryItem]) -> list[str]:
    notes = []
    for item in items:
        if item.expiry_date and item.expiry_date < date.today():
            if item.estimate:
                reason = f"The estimated date ({item.expiry_date}) has passed."
                guidance = "Check the original label and storage conditions before discarding."
            else:
                reason = f"The supplied date ({item.expiry_date}) has passed."
                guidance = (
                    "Check the date type and follow the package's storage and disposal directions."
                )
            notes.append(f"{item.name} excluded. {reason} {guidance}")
    return notes


def has_priority(items: list[PantryItem]) -> bool:
    today = date.today()
    return any(is_due_soon(item.days_until_expiry(today)) for item in items)


def ask(question: Question) -> State:
    return {"question": question.model_dump(mode="json"), "result": None, "answer": None}


DATE_PROMPT = "Enter the purchase date to estimate expiry."


def finish(result: WorkflowResult) -> State:
    return {"question": None, "result": result.model_dump(mode="json"), "answer": None}


def no_priority(items: list[PantryItem]) -> WorkflowResult:
    return WorkflowResult(
        status="no_priority",
        notices=notices(items),
        explanation=NO_PRIORITY_MESSAGE,
    )


def build_workflow(db: psycopg.Connection, session: Session, saver: PostgresSaver):
    tools = PantryTools(db, session)

    def read() -> list[PantryItem]:
        return tools.get_pantry_items.invoke({})

    def review(state: State) -> State:
        items = read()
        for item in items:
            if item.expiry_date is None and item.id not in state.get("skipped", []):
                return ask(Question(kind="date", item=item, message=DATE_PROMPT))
        if not has_priority(items):
            return finish(no_priority(items))
        return {"question": None, "answer": None, "result": None}

    def wait_for_confirmation(state: State) -> State:
        # Interrupt nodes replay on resume. All writes happen in a separate node.
        return {"answer": interrupt(state.get("question"))}

    def apply_answer(state: State) -> State:
        question = Question.model_validate(state.get("question"))
        answer = Confirmation.model_validate(state.get("answer"))
        if answer.action == "cancel":
            return finish(WorkflowResult(status="cancelled", notices=notices(read())))
        if answer.action == "add":
            with db.transaction():
                for item in answer.items:
                    tools.add_pantry_item.invoke({"item": item})
            return {"question": None}

        item = question.item
        if item is None:
            raise Conflict("Missing pantry batch.")
        current = next((row for row in read() if row.id == item.id), None)
        if not current or current.updated_at != item.updated_at:
            return {"question": None}  # Re-read edits made while waiting.
        if answer.action == "skip":
            return {"question": None, "skipped": [*state.get("skipped", []), item.id]}
        if answer.action == "lookup":
            retry = Question(
                kind="date",
                item=item,
                message=DATE_PROMPT,
                reference_date=answer.reference_date,
            )
            try:
                estimate = get_shelf_life.invoke(
                    {
                        "name": item.name,
                        "reference_date": answer.reference_date,
                    }
                )
            except LookupUnavailable as exc:
                retry.lookup_status = "unavailable"
                retry.message = str(exc)
                return ask(retry)
            if not estimate:
                retry.lookup_status = "no_match"
                retry.message = (
                    f"No sourced estimate for {item.name}. Enter the label date or skip."
                )
                return ask(retry)
            return ask(
                Question(
                    kind="estimate",
                    item=item,
                    estimate=estimate,
                    message=f"Use {estimate.estimated_date} as the estimated date for {item.name}?",
                )
            )

        estimate = question.estimate if answer.action == "accept" else None
        expiry = estimate.estimated_date if estimate else answer.expiry_date
        tools.update_pantry_item.invoke(
            {
                "item_id": item.id,
                "changes": PantryPatch(expiry_date=expiry),
                "estimate": estimate,
                "expected_version": item.updated_at.isoformat(),
            }
        )
        return {"question": None}

    def generate(state: State) -> State:
        originals: dict[int, str] = {}

        def read_pantry() -> dict[int, PantryItemInput]:
            rows = read()
            originals.update({row.id: row.name for row in rows})
            return {row.id: row for row in rows if row.id not in state.get("skipped", [])}

        try:
            response = llm.run_agent(read_pantry)
        except Exception as exc:
            if not has_priority(rows := read()):
                return finish(no_priority(rows))
            raise GenerationFailed(
                "OpenRouter or a recipe tool failed. Check model settings and retry."
            ) from exc

        if not response.recipes:
            if not has_priority(rows := read()):
                return finish(no_priority(rows))
            return ask(
                Question(
                    kind="extras",
                    suggested_extras=response.suggested_extras,
                    message=response.explanation or "Are any of these extra ingredients available?",
                )
            )

        @tool
        def save_recipes() -> WorkflowResult:
            """Refresh and lock the pantry, validate every recipe, and save its snapshots."""
            with db.transaction():
                rows = list_items(db, session.user_id, lock=True)
                if not has_priority(rows):
                    return no_priority(rows)
                items = {row.id: row for row in rows if row.id not in state.get("skipped", [])}
                if any(i in items and items[i].name != name for i, name in originals.items()):
                    raise Conflict("Pantry changed during generation. Please try again.")
                try:
                    checked = validate_recipes(response, dict(items), date.today())
                except ValueError as exc:
                    raise Conflict(
                        "The recipes no longer match the pantry. Please try again."
                    ) from exc
                saved = persist_recipes(db, session, uuid4(), checked, items)
                return WorkflowResult(
                    status="ready",
                    recipes=saved,
                    notices=notices(rows),
                    explanation=checked.explanation,
                )

        return finish(save_recipes.invoke({}))

    def after_review(state: State) -> str:
        if state.get("result"):
            return END
        return "wait" if state.get("question") else "generate"

    def after_answer(state: State) -> str:
        if state.get("result"):
            return END
        return "wait" if state.get("question") else "review"

    graph = StateGraph(State)
    graph.add_node("review", review)
    graph.add_node("wait", wait_for_confirmation)
    graph.add_node("apply", apply_answer)
    graph.add_node("generate", generate)
    graph.add_edge(START, "review")
    graph.add_conditional_edges("review", after_review)
    graph.add_edge("wait", "apply")
    graph.add_conditional_edges("apply", after_answer)
    graph.add_conditional_edges("generate", after_review)
    return graph.compile(checkpointer=saver)


def validate_answer(question: Question, answer: Confirmation) -> None:
    allowed = {
        "date": {"date", "lookup", "skip", "cancel"},
        "estimate": {"accept", "date", "skip", "cancel"},
        "extras": {"add", "cancel"},
    }
    if answer.request_id != question.request_id or answer.action not in allowed[question.kind]:
        raise Conflict("This answer does not match the pending question.")
    if answer.action == "add":
        proposed = {i.name.casefold() for i in question.suggested_extras}
        supplied = {i.name.casefold() for i in answer.items}
        if not supplied <= proposed or len(supplied) != len(answer.items):
            raise Conflict("Only confirm the suggested extras, once per item.")


def run_workflow(
    url: str,
    db: psycopg.Connection,
    session: Session,
    answer: Confirmation | None = None,
    *,
    pending_only: bool = False,
) -> WorkflowResult | None:
    config: RunnableConfig = {"configurable": {"thread_id": str(session.id)}}
    # The request owns the connection. Serialize concurrent answers to the same thread.
    lock = db.execute(
        "SELECT pg_try_advisory_lock(hashtextextended(%s, 0))", (str(session.id),)
    ).fetchone()
    if not lock or not lock[0]:
        raise Conflict("This session is already processing a request.")
    try:
        with PostgresSaver.from_conn_string(checkpoint_url(url)) as saver:
            graph = build_workflow(db, session, saver)
            snapshot = graph.get_state(config)
            paused = snapshot.interrupts
            if answer is not None:
                if not paused:
                    raise Conflict("No question is waiting for confirmation.")
                validate_answer(Question.model_validate(paused[0].value), answer)
                graph.invoke(Command(resume=answer.model_dump(mode="json")), config)
            elif not paused:
                if pending_only:
                    return None
                graph.invoke(
                    {"skipped": [], "question": None, "answer": None, "result": None}, config
                )
            snapshot = graph.get_state(config)
            if snapshot.interrupts:
                question = Question.model_validate(snapshot.interrupts[0].value)
                return WorkflowResult(
                    status="needs_confirmation",
                    pending=question,
                    notices=notices(list_items(db, session.user_id)),
                )
            result = WorkflowResult.model_validate(snapshot.values["result"])
            if result.status == "ready":
                # The recipe tables own history. Only unfinished requests need to resume.
                saver.delete_thread(str(session.id))
            return result
    finally:
        db.execute("SELECT pg_advisory_unlock(hashtextextended(%s, 0))", (str(session.id),))
