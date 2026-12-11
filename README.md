# shopdesk

**A Streamlit storefront and shop-operations workspace with optional AI-assisted order processing.**

Customers can browse the live catalogue, build a basket, and send an order request. Shop staff can review requests, manage inventory, and review saved orders and reply drafts. The AI assistant is optional and pauses for staff approval before it changes shop data.

> shopdesk does not take payments or send messages to customers. Reply drafts must be sent manually.

## Features

### Customer storefront

- Browse and search products, prices, and current availability.
- Add products to a basket and submit an order request with an optional note.
- See an estimated total. Submitting a request does not reserve stock or confirm availability.

### Staff workspace

- Sign in with a shared staff password to access the owner dashboard.
- Monitor recorded revenue, orders, stock alerts, and pending requests; the overview refreshes every five seconds.
- Review pending requests, process them with the assistant, or cancel them. Cancelling permanently deletes the pending request.
- View completed requests in history.
- Search the catalogue and record stock restocks or sales. Staff stock adjustments update `stock.csv` immediately.
- Review saved orders, download `orders.csv`, and read reply drafts.
- Clear the saved assistant activity log. This clears `run_log.txt` only; it does not clear orders, drafts, or inbox history.

### AI-assisted workflow

- Look up products and check stock using the catalogue.
- Pause for staff approval before saving an order, updating stock, or saving a reply draft. Staff can approve, edit, or reject each proposed action.
- Retry a timed-out model request or stop the run. Actions already approved are not rolled back if a run is stopped partway through.
- Run the inbox workflow interactively from a terminal with `python agent.py`.

## Agent design

shopdesk uses a single LLM agent built from scratch around a think, act, observe loop
(`run_agent_session` in `agent.py`). No agent framework is used.

| Phase | What happens |
|---|---|
| **Think** | The model receives the conversation so far and chooses the next tool or finishes. |
| **Act** | The app runs the chosen tool from `tools.py`. Risky tools pause for approval first. |
| **Observe** | The tool result is added to the conversation and the loop repeats. |

The loop ends when the model returns a final summary or after `MAX_STEPS` (10) steps.
A request that hits the step limit or a timeout stays pending for staff to finish.

| Tool | Risk | Purpose |
|---|---|---|
| `find_item` | Read-only | Map customer wording to catalogue items. |
| `check_stock` | Read-only | Check availability and price. |
| `save_order` | Needs approval | Record a confirmed order. |
| `update_stock` | Needs approval | Adjust stock quantity. |
| `draft_reply` | Needs approval | Save a reply draft for staff to send. |

Before a risky tool runs, the loop pauses and staff can approve, edit the arguments,
or reject. A rejection is returned to the model as an observation so it can choose
another approach.

## Screenshots

These captures illustrate the storefront and staff workspace. Review them before publishing: replace or redact any real customer names, messages, order details, stock levels, or other business information.

### Customer storefront

![Customer storefront catalogue](screenshot/ui1.png)

![Customer basket and order request form](screenshot/ui2.png)

![Customer order request confirmation](screenshot/ui3.png)

### Staff workspace

![Live shop overview](screenshot/overview.png)

![Pending customer request in the inbox](screenshot/ui5.png)

![Inventory catalogue and stock levels](screenshot/inventory.png)

![Saved orders](screenshot/orders.png)

![Customer reply drafts](screenshot/replies.png)

![Staff approval before an assistant action](screenshot/HITL.png)

![Assistant activity log](screenshot/activity.png)

## Requirements

- Python 3.10 or later.
- Dependencies listed in `requirements.txt`.
- `stock.csv` in the project root.
- `STAFF_PASSWORD` to enable staff sign-in.
- `LLM_API_KEY` (or `GROQ_API_KEY`) and a compatible provider to use AI-assisted processing.

The configured provider must support OpenAI-compatible Chat Completions with function/tool calling. The storefront and non-AI staff pages can be used without an LLM API key.

## Quick start

Run these commands from the project directory.

### Windows PowerShell

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

### macOS or Linux

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
test -f .env || cp .env.example .env
```

Edit `.env` and set a provider API key and a strong staff password:

```dotenv
LLM_API_KEY=your_provider_key
STAFF_PASSWORD=use_a_long_random_password
```

`LLM_BASE_URL` and `LLM_MODEL` can be changed for another compatible provider. Never put real credentials in source files or commit `.env`.

Start the unified app:

```bash
streamlit run app.py
```

Open the local URL printed by Streamlit. Customers see the storefront by default. Staff can open **Owner sign in** in the sidebar and enter the configured `STAFF_PASSWORD`.

The terminal workflow is also available:

```bash
python agent.py
```

It processes the pending inbox interactively and asks for approval before each data-changing assistant action.

## Configuration

Settings are loaded from `.env`. Defaults are shown below.

| Variable | Required for | Default | Description |
|---|---|---|---|
| `LLM_API_KEY` or `GROQ_API_KEY` | AI processing | None | Provider API key. `LLM_API_KEY` takes precedence if both are set. |
| `STAFF_PASSWORD` | Staff pages | staff | Shared password for the owner workspace. Without it, staff sign-in is unavailable. |
| `LLM_BASE_URL` | AI processing | `https://api.groq.com/openai/v1` | OpenAI-compatible API endpoint. |
| `LLM_MODEL` | AI processing | `openai/gpt-oss-20b` | Chat model name for the configured provider. |
| `LLM_TIMEOUT_SECONDS` | AI processing | `120` | Timeout for a model request. |
| `LLM_MAX_RETRIES` | AI processing | `3` | SDK retries for transient request failures. |

After automatic request retries are exhausted, the app can pause the current run so staff can retry it or stop it.

## How orders and data work

1. A customer submits a basket through the storefront. The request is saved to the local inbox database.
2. Staff review the request in **Inbox** and start the assistant if they want AI help.
3. The assistant looks up requested products and checks availability. Staff review each proposed order, stock update, or reply draft before it is saved.
4. A finished request moves from **Pending** to **Completed history**. A cancelled pending request is permanently deleted.
5. Any reply draft remains for staff to send manually.

The assistant saves orders and adjusts stock as separate actions. If a run is stopped partway through, previously approved actions remain; review the orders, stock, and activity log before retrying.

### Catalogue format

`stock.csv` is required and uses these columns:

```csv
item,aliases,price_pkr,qty
Example item,alias one|alias two,100,10
```

Use pipe-separated aliases, integer prices in PKR, and integer quantities. The app updates this file when staff record a restock or sale.

### Legacy inbox import

On its first initialization, the inbox database imports non-empty lines from `inbox.txt` in this format:

```text
Customer name: message text
```

The import is recorded in the database and is not repeated on later starts.

## Project structure

| Path | Purpose |
|---|---|
| `app.py` | Unified Streamlit app, staff sign-in, dashboard, inbox, inventory, orders, and activity pages. |
| `storefront.py` | Customer catalogue, basket, and order-request workflow; also contains the storefront rendering entry point. |
| `agent.py` | LLM requests, interactive approval workflow, timeout recovery, logging, and terminal entry point. |
| `tools.py` | Catalogue lookup, stock updates, order saving, and reply-draft operations. |
| `inbox_store.py` | SQLite-backed pending and completed inbox, including legacy import and cancellation. |
| `stock.csv` | Product catalogue and current quantities; required at runtime. |
| `requirements.txt` | Python dependencies. |
| `.env.example` | Environment-variable template. |
| `.streamlit/config.toml` | Streamlit theme configuration. |
| `screenshot/` | README screenshots. |
| `tests/` | Unit tests for agent sessions, inbox storage, and storefront requests. |

## Local data and privacy

The app stores its working data alongside the source files:

| File | Purpose |
|---|---|
| `inbox.sqlite3` | Pending requests and completed-message history; created automatically. |
| `inbox.txt` | Optional legacy import source. |
| `orders.csv` | Saved order records; created when the first order is saved. |
| `drafts.txt` | Reply drafts for staff to send manually. |
| `run_log.txt` | Assistant activity and tool results; created when the assistant logs activity. |

These files can contain customer or business information. They are excluded by `.gitignore`; keep private backups as needed. The current `stock.csv` is not ignored, so replace shop-specific catalogue data with safe demo data before publishing a public repository.

When AI processing is used, customer request text and relevant tool results are sent to the configured LLM provider. Review that provider's data-handling terms before using real customer information.

## Security and limitations

- `.env` contains credentials and must never be committed.
- `STAFF_PASSWORD` is a lightweight shared-password gate, not a full authentication system. Use hosting-level authentication for an internet-facing deployment.
- Basket availability is checked again during processing; items are not reserved when a request is submitted.
- There is no payment processing, automatic message delivery, or WhatsApp integration.
- AI output can be incorrect. Staff should review each proposed action and verify the resulting order and stock.
- Approved actions are not automatically undone if a later step fails or the run is stopped.

## Possible future work

These are ideas for future development, not features currently available:

- Make order confirmation and stock changes transactional and retry-safe, reducing the chance of partially applied orders.
- Add individual staff accounts, roles, and stronger authentication for production deployments.
- Move catalogue, orders, and drafts to structured persistent storage, with backup and restore support.
- Add optional messaging or payment integrations with explicit owner approval and clear customer consent.
- Expand automated tests and add a deployment workflow.

## Running tests

With the project environment activated, run:

```bash
python -m unittest discover -s tests -v
```
---
## License

MIT License — see [LICENSE](LICENSE) for details.
