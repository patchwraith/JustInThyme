# Just In Thyme

Just In Thyme helps you decide what to cook first. Enter the ingredients you have, how much you have and when they expire. The app highlights what’s due soon and suggests recipes that use it.

[Run locally](#run-locally) · [Try the app](#try-the-app) · [Stop and restart](#stop-and-restart) · [Troubleshooting](#troubleshooting) · [Technical reference](#technical-reference)

## Run locally

You’ll need a copy of this project, a browser and internet access for setup. You only need to install **uv** yourself. It handles Python, the web interface and the local database.

| What you want to try | What you need |
| --- | --- |
| Add, edit and filter ingredients | No account or key. Enter an expiry date for each item. |
| Generate recipes or estimate missing dates | Internet access and an [OpenRouter API key](https://openrouter.ai/settings/keys). Both features use your account’s credits. |

**Leaving the expiry date blank triggers an automatic lookup** when the item appears in the pantry. The app reuses a cached result when available. Entering a date skips the lookup.

### 1. Open the project and check for uv

If you downloaded a ZIP, extract it first. In VS Code, choose **File → Open Folder** and select the folder containing `README.md`, `backend` and `frontend`. Choose **Terminal → New Terminal**. You can also open a terminal directly in that folder.

Run this command to check for `uv`, the tool that installs the project’s dependencies.

```sh
uv --version
```

If you see a version number, continue to step 2.

<details>
<summary>If the command is missing, install uv</summary>

Run the command for your operating system from the [uv installation guide](https://docs.astral.sh/uv/getting-started/installation/).

**macOS or Linux**

```sh
curl -LsSf https://astral.sh/uv/install.sh | sh
```

**Windows PowerShell**

```powershell
winget install --id=astral-sh.uv -e
```

Restart your terminal or VS Code, reopen the project folder and run `uv --version` again.

</details>

### 2. Install the app

Starting in the folder that contains this README, run these commands in order. Stop if a command reports an error.

```sh
uvx --from nodejs-wheel npm --prefix frontend ci
cd backend
uv sync --locked
```

The first command builds the web interface using [Node.js and npm](https://pypi.org/project/nodejs-wheel/). The last command [gets Python 3.13 if needed](https://docs.astral.sh/uv/guides/install-python/), creates `backend/.venv` and installs [embedded PostgreSQL](https://pypi.org/project/embedded-postgres/18.6.3/). You can run the app without activating the environment.

**Keep this terminal in `backend` for the remaining steps.**

### 3. Connect OpenRouter for recipes and estimates

**Trying the pantry without a key?** Skip to step 4.

1. Create a key on the [OpenRouter keys page](https://openrouter.ai/settings/keys) and check that your account has credits.
2. In VS Code, open [`backend/.env.example`](backend/.env.example). Choose **File → Save As** and save it as `.env` in the same `backend` folder. If `backend/.env` already exists, open it directly.
3. In `.env`, paste your key immediately after `OPENROUTER_API_KEY=` and save the file. The example uses `your_key_here` to show where the key goes.

```dotenv
OPENROUTER_API_KEY=your_key_here
OPENROUTER_MODEL=openai/gpt-5.4-mini
```

Keep `.env` private. Git ignores it. Leave `.env.example` free of keys so others can use it as a template.

### 4. Start the app

In the same terminal, run the following command and leave it running.

```sh
uv run --locked fastapi dev app/main.py
```

Wait for the database message below and then `Application startup complete.`

```text
Embedded PostgreSQL is ready. SELECT 1 passed. Schema initialized.
```

Open **[Just In Thyme at http://127.0.0.1:8000/](http://127.0.0.1:8000/)** in your browser. On a first visit you should see **My pantry** and **Your pantry is empty**. The app creates your session automatically.

## Try the app

### Add three ingredients

Under **Add ingredient**, fill in one row at a time and click **Add to pantry** after each. Pick the dates relative to today using the calendar. These are sample entries for the demo.

| Ingredient | Quantity | Unit | Expiry date |
| --- | ---: | --- | --- |
| Chicken | 1 | lb | Tomorrow |
| Tomatoes | 200 | g | Two days from today |
| Pasta | 1 | kg | Seven days from today |

Under **On hand**, select **Due soon**. You should see chicken and tomatoes. Select **All** to see the pasta again. To try editing, click the pencil next to the tomatoes, change the quantity to **250** and click **Save changes**. Refresh the page and check that it still shows **250 g**.

**Without a key**, you’ve completed the pantry demo. You can [stop the app](#stop-and-restart) or [run the tests](#run-the-tests) without spending credits.

### Find a recipe

1. Click **Find recipes**. The app looks for ingredients due today or in the next three days. In this example, every recipe should use chicken because it’s due first. The pasta can still be part of the dish.
2. When **Recipe history** opens, look for the light green cards under **Latest suggestions**. Each card shows the generation date and time in your local time zone, including seconds.
3. Select a recipe title. **From your pantry** lists the amounts you’ll use. **Kitchen basics** shows measured amounts of oil, spices or water when needed.
4. Read the numbered steps under **Method**, then click **Back to pantry**. Your quantities stay the same because the recipes are alternatives.

The app aims for three dishes. If it needs more ingredients, select only the ones you have and click **Add selected & continue**, or choose **Cancel request**.

### Compare new and previous recipes

After your first search, you’ll see only **Latest suggestions**. To compare two sets, click **Find recipes** again. This uses OpenRouter credits. Once the new recipes are ready, they take the top spot and the earlier cards move to **Previous recipes** below.

Each pantry keeps **up to 10 recipes total** across all sessions. If your latest search returns three recipes, there’s room for seven earlier recipes. The app deletes the oldest recipes beyond that limit at startup and whenever it saves new suggestions. Your pantry items stay intact.

### Try an estimated expiry date

1. Add **spinach** with a quantity of **100 g** and leave **Expiry date** blank.
2. Check **Purchased on**, which defaults to today. The app looks up a general storage duration for spinach and adds it to the purchase date.
3. Review **Source** and **Suggested expiry**. Click **Confirm** to save the date. The pantry marks it **Est.** If there’s no supported estimate, choose **Enter expiry date** or leave the item undated.

If you click **Find recipes** with an undated item, the app pauses. Enter a date, request and confirm an estimate, or choose **Skip this item** to leave it out of this request.

Recipes are AI-generated. Use estimated dates for planning only. Check the package label and storage conditions before cooking.

## Stop and restart

Press **Ctrl+C** in the server terminal to stop the app and PostgreSQL. The database stays in `backend/.pgdata/`.

Next time, open a new terminal in the folder containing this README and run just these two commands.

```sh
cd backend
uv run --locked fastapi dev app/main.py
```

Return to [the app](http://127.0.0.1:8000/) in the same browser profile using the same address. The browser remembers your session. **New session** keeps your pantry and recipe history. A private window or a different browser profile starts a separate pantry.

## Troubleshooting

| What you see | What to do |
| --- | --- |
| The first install command fails | Check that your terminal is in the folder containing `frontend`. If Node.js and npm are already installed, you can run `npm --prefix frontend ci` there and continue with `cd backend`. |
| The browser can’t connect | Check that the server terminal is still running. Open [the health check](http://127.0.0.1:8000/health). A running API returns `{"status":"ok"}`. |
| The home page opens API documentation | The web interface is missing. Stop the server, run `uvx --from nodejs-wheel npm --prefix ../frontend ci` from `backend`, then start it again. |
| No confirmed item is due | Check **Due soon**. For the demo, set the chicken’s date to tomorrow. Past dates and dates more than three days away cannot start a recipe search. |
| **Find recipes** or editing is disabled | Add an item if the pantry is empty. If **Confirmation needed** is showing, answer the question or click **Cancel request**. |
| **Web search unavailable** or a recipe generation error | Check your internet connection, credits and both lines in `backend/.env`. Restart after changing settings. You can still enter dates manually. |
| **No source found for a general estimate** | The search found no supporting citation. Use **Enter expiry date** to supply the label date. |
| PostgreSQL fails to start | Read the first error in the terminal and check `backend/.pgdata/log` if present. Use a regular user account and a writable project folder. Keep `.pgdata` to preserve your pantry. |

## Technical reference

### Run the tests

From `backend`, run the following command. The [tests](backend/tests) simulate OpenRouter responses and use [temporary databases](backend/tests/conftest.py). They need no API key or running server.

```sh
uv run --locked pytest -q
```

<details>
<summary>Check the installation, inspect the configured model or rebuild the interface</summary>

Run these commands from `backend` to check the Python version and installed packages. Expect Python 3.13.x and compatible dependencies.

```sh
uv run --locked python --version
uv pip check
```

With `.env` configured, print the model ID locally. This checks that the settings load without contacting OpenRouter or validating the key.

```sh
uv run --locked python -c "from app.llm import create_chat_model; print(create_chat_model().model)"
```

After editing the [React interface](frontend/app.jsx) or [styles](frontend/styles.css), rebuild from `backend` and refresh the browser.

```sh
uvx --from nodejs-wheel npm --prefix ../frontend run build
```

</details>

### Architecture

[FastAPI](backend/app/main.py) serves the React app and the API on the same port. [Pydantic](backend/app/schemas) validates requests and recipe drafts. [LangGraph](backend/app/workflow.py) manages the steps that can pause for a user’s answer.

```mermaid
%%{init: {"theme": "base", "look": "classic", "htmlLabels": false, "themeVariables": {"fontFamily": "Arial", "fontSize": "16px", "primaryColor": "#ffffff", "primaryTextColor": "#222222", "primaryBorderColor": "#888888", "secondaryColor": "#ffffff", "tertiaryColor": "#ffffff", "lineColor": "#888888"}, "themeCSS": "marker[id$=pointStart] path { stroke: none; transform-origin: 0 0; transform: translate(1.583333px, 0.833333px) scale(0.833333); } marker[id$=pointEnd] path { stroke: none; transform-origin: 0 0; transform: translate(0.583333px, 0.833333px) scale(0.833333); }"}}%%
%% Align arrow tips with the outside edge of the 1px node borders.
block-beta
    columns 5

    UI["React frontend"]:2 space:3
    space:5
    API["Python API<br/>Pydantic + sessions"]:2 space:3
    space:5
    AGENT["Recipe agent runtime<br/>LangChain + LangGraph"]:2 space LLM["OpenRouter<br/>Recipe generation"]:2
    space:5
    TOOLS["Agent tool layer<br/>Database + API calls"]:2 space REFERENCE["OpenRouter web search<br/>Estimated storage days"]:2
    space:5
    DB[("PostgreSQL<br/>Data + workflow state")]:2 space:3

    UI <--> API
    API <--> AGENT
    AGENT <--> TOOLS
    TOOLS <--> DB
    AGENT <--> LLM
    TOOLS <--> REFERENCE
```

[Diagram source](architecture.mmd)

#### How a recipe request works

1. **Check the pantry.** The [API](backend/app/api.py) identifies the session owner. The workflow asks about undated items, excludes past dates and calculates days remaining in Python. If nothing is due within the window, it returns `no_priority` without calling the recipe model.
2. **Draft recipes.** The [LangChain agent](backend/app/llm.py) calls `get_expiring_ingredients` and then `validate_recipes`. A typical run uses two OpenRouter model calls. The model receives eligible ingredient names, batch IDs, quantities, units and priority flags. Session credentials stay local.
3. **Check each alternative.** [Pantry validation](backend/app/recipe_validation.py) checks batch IDs, quantities and units. Each recipe must use at least one batch from the earliest eligible date. [Assumed kitchen basics](backend/app/schemas/recipe.py) have measured quantities and cannot satisfy that rule. The app explains excluded suggestions and allows one correction if the draft is rejected.
4. **Save or ask for input.** The server locks and rechecks the batches before saving valid recipes together. If no dish is feasible, the workflow can ask about missing ingredients. It saves pending questions in PostgreSQL so the same session can resume after a restart.

#### How expiry lookups work

The [lookup tool](backend/app/shelf_life.py) sends only the normalized ingredient name to [OpenRouter web search](https://openrouter.ai/docs/guides/features/server-tools/web-search). Each lookup allows one search with up to four results. The tool checks for a supporting phrase in the cited text. Python adds the returned number of days to the purchase date.

The server keeps up to 256 ingredient lookups in memory, including searches with no supported result. Changing the quantity or purchase date reuses a cached duration. Restarting clears this cache. Confirmed estimates and their sources remain in PostgreSQL.

### API and data

<details>
<summary>Try the API in Swagger and review the endpoints</summary>

1. With the app running, open [Swagger UI](http://127.0.0.1:8000/docs). Expand `POST /sessions`, click **Try it out**, leave `X-Session-ID` blank and click **Execute**. This creates a separate pantry.
2. Copy the returned `session_id` into `X-Session-ID` when trying `GET /pantry`. A new pantry returns `[]`. Keep the session ID private.
3. Use `POST /pantry` to add an item. Use `YYYY-MM-DD` for calendar dates. The [browser app](frontend/app.jsx) handles the session header automatically.

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/health` | Check that FastAPI responds. This makes no database or model call. |
| POST | `/sessions` | Start a new pantry, or pass an existing session header to share its pantry. |
| GET | `/sessions/current` | Read the current session. |
| GET, POST | `/pantry` | List batches or add one. |
| PATCH, DELETE | `/pantry/{item_id}` | Edit or remove a batch. |
| GET | `/pantry/shelf-life` | Look up durations and sources for undated batches. Uncached searches use credits. |
| POST | `/pantry/{item_id}/estimate` | Send `purchase_date` to preview. Resend it with the returned estimate object in `confirm` to save. |
| POST | `/recipes/generate` | Start a recipe request. |
| GET | `/recipes/pending` | Retrieve an unanswered question without a model call. |
| POST | `/recipes/confirm` | Answer a question using its `request_id` and an `action`. |
| GET | `/recipes/history` | Return up to 10 recipes, newest first. Cards sharing the first recipe’s `generation_id` appear under **Latest suggestions**. |

When a request returns `needs_confirmation`, use `pending.request_id` in your [answer](backend/app/schemas/workflow.py). Send `date` with `expiry_date`, `lookup` with `reference_date`, `accept` for a proposed estimate, `skip` to omit an item, `add` with the selected `items`, or `cancel` to stop. A stale answer returns HTTP 409. A failed recipe model or tool call returns HTTP 502.

</details>

<details>
<summary>Inspect the PostgreSQL tables and saved sessions</summary>

At startup the [database connection](backend/app/database/connection.py) runs `SELECT 1`, applies [schema.sql](backend/app/database/schema.sql) and prepares LangGraph checkpoints. While the app runs, the `postgres` database has these tables in the `public` schema.

| Tables | Stored data |
| --- | --- |
| `users`, `sessions` | Pantry owners and their sessions. The browser stores the current session ID under `thyme.session`. |
| `pantry_items`, `pantry_estimates` | One row per batch and separate details for accepted estimates. Deleting a batch removes its estimate. |
| `recipes`, `recipe_ingredients` | Each suggestion has a `created_at` timestamp. Recipes from one request share a `generation_id`. Ingredient snapshots preserve quantities and mark kitchen basics with `is_staple`. |

The [history query](backend/app/database/recipes.py) sorts recipes by `created_at`, newest first. If timestamps match, the higher recipe ID comes first. When the app removes an older recipe, PostgreSQL also deletes its ingredient snapshots.

LangGraph uses the session ID to resume pending questions from the `workflow` schema. After a successful recipe request, the app clears that session’s checkpoints so the recipe tables hold the saved history.

</details>
