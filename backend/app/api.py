from collections.abc import Generator
from datetime import date, datetime
from typing import Annotated
from uuid import UUID

import psycopg
from fastapi import APIRouter, Depends, Header, HTTPException, Response
from pydantic import BaseModel

from .database.connection import embedded_database
from .database.pantry import delete_item
from .database.recipes import history
from .database.sessions import Session, create_session, get_session
from .schemas.pantry import (
    PantryItem,
    PantryItemInput,
    PantryPatch,
    ShelfEstimate,
    StorageDuration,
)
from .schemas.workflow import Confirmation, SavedRecipe, WorkflowResult
from .shelf_life import LookupUnavailable, get_shelf_life, lookup_duration
from .tools import PantryTools
from .workflow import Conflict, GenerationFailed, run_workflow

router = APIRouter()
DatabaseURL = Annotated[str, Depends(embedded_database, scope="lifespan")]


def connect(url: DatabaseURL) -> Generator[psycopg.Connection]:
    with psycopg.connect(url, autocommit=True, connect_timeout=5) as db:
        yield db


Database = Annotated[psycopg.Connection, Depends(connect)]
SessionHeader = Annotated[UUID, Header(alias="X-Session-ID")]


def current_session(db: Database, session_id: SessionHeader) -> Session:
    session = get_session(db, session_id)
    if session is None:
        raise HTTPException(404, "Unknown session.")
    return session


CurrentSession = Annotated[Session, Depends(current_session)]


class SessionResponse(BaseModel):
    session_id: UUID
    user_id: UUID
    created_at: datetime


@router.post("/sessions", status_code=201, tags=["Sessions"])
def start_session(
    db: Database, previous: Annotated[UUID | None, Header(alias="X-Session-ID")] = None
) -> SessionResponse:
    """Omit the header for a new pantry. Supply an existing session to share its pantry."""
    owner = current_session(db, previous).user_id if previous else None
    session = create_session(db, owner)
    return SessionResponse(
        session_id=session.id, user_id=session.user_id, created_at=session.created_at
    )


@router.get("/sessions/current", tags=["Sessions"])
def read_session(session: CurrentSession) -> SessionResponse:
    return SessionResponse(
        session_id=session.id, user_id=session.user_id, created_at=session.created_at
    )


@router.get("/pantry", tags=["Pantry"])
def get_pantry(db: Database, session: CurrentSession) -> list[PantryItem]:
    return PantryTools(db, session).get_pantry_items.invoke({})


@router.get("/pantry/shelf-life", tags=["Pantry"])
def preview_shelf_life(db: Database, session: CurrentSession) -> dict[int, StorageDuration | None]:
    """Look up general durations for undated batches in the current pantry."""
    items = PantryTools(db, session).get_pantry_items.invoke({})
    try:
        return {i.id: lookup_duration(i.name) for i in items if not i.expiry_date}
    except LookupUnavailable as exc:
        raise HTTPException(503, str(exc)) from exc


class EstimateRequest(BaseModel):
    purchase_date: date
    confirm: ShelfEstimate | None = None


@router.post("/pantry/{item_id}/estimate", tags=["Pantry"])
def estimate_batch(
    item_id: int,
    request: EstimateRequest,
    db: Database,
    session: CurrentSession,
) -> ShelfEstimate | None:
    """Preview from purchase. Save only when the user confirms that exact suggestion."""
    if request.purchase_date > date.today():
        raise HTTPException(422, "Purchase date cannot be in the future.")
    tools = PantryTools(db, session)
    item = next((i for i in tools.get_pantry_items.invoke({}) if i.id == item_id), None)
    if item is None:
        raise HTTPException(404, "Unknown pantry item.")
    if item.expiry_date:
        raise HTTPException(409, "This batch already has an expiry date. Refresh the pantry.")
    try:
        estimate = get_shelf_life.invoke(
            {"name": item.name, "reference_date": request.purchase_date}
        )
    except LookupUnavailable as exc:
        raise HTTPException(503, str(exc)) from exc
    if request.confirm is not None:
        if estimate is None or estimate != request.confirm:
            raise HTTPException(409, "The estimate changed. Refresh the pantry.")
        saved = tools.update_pantry_item.invoke(
            {
                "item_id": item.id,
                "changes": PantryPatch(expiry_date=estimate.estimated_date),
                "estimate": estimate,
                "expected_version": item.updated_at.isoformat(),
            }
        )
        if saved is None:
            raise HTTPException(409, "The batch changed. Refresh the pantry.")
    return estimate


@router.post("/pantry", status_code=201, tags=["Pantry"])
def add_batch(item: PantryItemInput, db: Database, session: CurrentSession) -> PantryItem:
    """Add a batch. Omit expiry_date to preview storage guidance in the pantry."""
    return PantryTools(db, session).add_pantry_item.invoke({"item": item})


@router.patch("/pantry/{item_id}", tags=["Pantry"])
def edit_batch(
    item_id: int, changes: PantryPatch, db: Database, session: CurrentSession
) -> PantryItem:
    saved = PantryTools(db, session).update_pantry_item.invoke(
        {"item_id": item_id, "changes": changes}
    )
    if saved is None:
        raise HTTPException(404, "Unknown pantry item.")
    return saved


@router.delete("/pantry/{item_id}", status_code=204, tags=["Pantry"])
def remove_batch(item_id: int, db: Database, session: CurrentSession) -> Response:
    if not delete_item(db, session.user_id, item_id):
        raise HTTPException(404, "Unknown pantry item.")
    return Response(status_code=204)


def _workflow(
    url: str,
    db: psycopg.Connection,
    session: Session,
    answer: Confirmation | None = None,
    *,
    pending_only: bool = False,
) -> WorkflowResult | None:
    try:
        return run_workflow(url, db, session, answer, pending_only=pending_only)
    except Conflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except GenerationFailed as exc:
        raise HTTPException(502, str(exc)) from exc
    except psycopg.Error as exc:
        raise HTTPException(503, "The recipe database is unavailable.") from exc


@router.post("/recipes/generate", tags=["Recipes"])
def generate(url: DatabaseURL, db: Database, session: CurrentSession) -> WorkflowResult:
    """Generate recipes or return the current question for this session."""
    result = _workflow(url, db, session)
    assert result is not None
    return result


@router.get("/recipes/pending", tags=["Recipes"])
def pending(url: DatabaseURL, db: Database, session: CurrentSession) -> WorkflowResult | None:
    """Restore a paused question without contacting the model."""
    return _workflow(url, db, session, pending_only=True)


@router.post("/recipes/confirm", tags=["Recipes"])
def confirm(
    answer: Confirmation, url: DatabaseURL, db: Database, session: CurrentSession
) -> WorkflowResult:
    """Answer the pending question using its request_id and a matching action."""
    result = _workflow(url, db, session, answer)
    assert result is not None
    return result


@router.get("/recipes/history", tags=["Recipes"])
def recipe_history(db: Database, session: CurrentSession) -> list[SavedRecipe]:
    """Return the pantry's 10 newest recipes, including the latest suggestions."""
    return history(db, session.user_id)
