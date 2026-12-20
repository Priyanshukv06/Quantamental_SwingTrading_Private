# Quantamental Swing Trading Terminal

**An Indian equity research pipeline with an interactive prediction terminal.** Seven Python stages collect market and company data, prepare quarterly training rows, fit LightGBM models, and publish predictions to BigQuery. A Next.js application presents results through a dashboard, screener, stock pages, watchlists, and a pipeline monitor.

[Live terminal](https://quantamental-swing-trading-private.vercel.app/) · [Architecture](docs/ARCHITECTURE.md) · [Modeling and limitations](docs/MODELING.md)

> **Status:** All seven stages passed the isolated Docker verification. The released weekday Cloud Run execution completed all six scheduled stages successfully on 20 December 2026; Saturday-only training was verified locally, not in that production run. See the [verification record](docs/VERIFICATION.md). This repository has no trading execution engine or realized-return backtest. Predictions are research outputs, not investment advice.

## At a glance

| Layer | Implementation |
| --- | --- |
| Sources | NSE listings, UDiFF and PR archives, public Kite instruments, Screener.in company pages, NSE board meetings |
| Storage | BigQuery for source data, features, metrics, predictions, explanations, and execution logs |
| Models | Three LightGBM regressors (upside, drawdown, average return) and one risk classifier |
| Backend | Python 3.13, Docker, Cloud Run Job, Cloud Build configuration |
| Frontend | Next.js 16, React 19, TypeScript, CSS Modules, NextAuth credentials, server-side BigQuery queries |

## Architecture

```mermaid
flowchart LR
    A[Market and company sources] --> B[Seven Python stages]
    B --> C[(BigQuery)]
    B --> D[Cloud Storage evaluation plots]
    C --> E[Next.js API routes]
    E --> F[Dashboard / Screener / Stock / Watchlist / Monitor]
    G[Cloud Run Job] --> B
    H[Cloud Build release] --> G
```

`orchestrator.py` runs stages 1–5 and 7 in its daily profile; its Saturday profile also runs stage 6. It records per-stage results in `pipeline.execution_log`. The `asia-south1` Cloud Build trigger is configured outside this repository for `main` pushes that change Python files, `requirements.txt`, `Dockerfile`, or `cloudbuild.yaml`. Cloud Scheduler runs the job at **01:00 IST, Tuesday–Saturday**; stage 6 runs on Saturday.

| Stage | Script | Purpose |
| --- | --- | --- |
| 1 | `1_fetch_stocks.py` | Build the eligible equity universe in `stocks.all_listed_stocks`. |
| 2 | `2_fetch_indices.py` | Refresh NSE/BSE index instruments in `stocks.indices`. |
| 3 | `3_fetch_technicals.py` | Update stock price history and refresh logs; downstream BigQuery views calculate technical and ranking inputs. |
| 4 | `4_fetch_fundamentals.py` | Parse company statements into `fundamentals`. |
| 5 | `5_fetch_and_clean_earnings.py` | Collect NSE board-meeting notices and derive quarter-level timing proxies. |
| 6 | `6_model_train.py` | Evaluate models chronologically; write metrics and upload plots. |
| 7 | `7_model_prediction.py` | Fit on concluded quarters; predict the latest quarter; write changed predictions and SHAP explanations. |

Details: [pipeline and sources](docs/PIPELINE.md), [architecture](docs/ARCHITECTURE.md).

## Terminal tour

The terminal is access controlled. The images below were captured from the public demo account on 20 December 2026; numbers change as pipeline runs complete. These screens are implemented in `frontend/src/app/(dashboard)`:

![Live demo dashboard with summary cards and ranked picks](docs/assets/dashboard-screen.png)

![Live demo screener with prediction, risk, and sector controls](docs/assets/screener-screen.png)

![Live sign-in screen with a demo-account option](docs/assets/login-screen.png)

The compact map below shows the navigation and the relationship between filters and results:

![Illustrative terminal screen map showing navigation, summary cards, screener filters, and results](docs/assets/terminal-screen-map.svg)

*Illustrative component map; the preceding screenshots show actual public demo pages.*

| Screen | What you can do |
| --- | --- |
| **Dashboard** (`/dashboard`) | Review analyzed-stock count, passing picks, average predicted upside, last successful run, and top picks. |
| **Screener** (`/screener`) | Apply prediction and sector filters, sort results, toggle percentage/price display, and save filter presets. |
| **Stock detail** (`/stock/[symbol]`) | Inspect one stock's predictions and available supporting charts/explanations. |
| **Watchlist** (`/watchlist`) | Organize tracked symbols in named watchlists. |
| **Model Monitor** (`/monitor`) | Review pipeline statuses and model-related outputs. |

### Screen a stock

1. Sign in and open **Screener** from the sidebar.
2. Set minimum predicted upside and average target, maximum risk probability and drawdown, minimum reward/risk ratio, and optional sector L2/L3.
3. Select **Run Screen**. Click a column heading to sort or a symbol to open its detail page.
4. Save the criteria as a named preset if useful. The initial criteria are **20% upside, 5% average target, and 50% maximum risk probability**.

The browser applies these criteria to the latest rows returned by `/api/screener`. The values are model estimates. See the [terminal and filter guide](docs/TERMINAL.md) for exact field behavior.

## Local setup

Prerequisites: Python 3.13, a Node.js version supported by Next.js 16, and a GCP identity with access to the configured BigQuery datasets. Stage 6 also needs Cloud Storage permission. This repository does not provision cloud resources.

```powershell
# Backend dependencies
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python orchestrator.py --help
```

The Python scripts point at `adk-mini-project` and use Application Default Credentials. A normal run **writes cloud data**; use an isolated project or write-intercepted harness for development checks.

```powershell
cd frontend
npm ci
# Configure AUTH_SECRET and GCP_PROJECT_ID in .env.local.
# Provide GOOGLE_APPLICATION_CREDENTIALS_JSON or local ADC for BigQuery.
npm run dev
```

Open `http://localhost:3000`. Credential sign-in reads `frontend/src/data/users.json`; a valid account must be provisioned. Never commit keys or real passwords. See [frontend setup](docs/TERMINAL.md) and [operations](docs/OPERATIONS.md).

## Release and cost

`cloudbuild.yaml` builds and pushes `pipeline:latest`, deletes older untagged versions, updates the `quantamental-daily` Cloud Run Job, then starts an execution. The external **regional `asia-south1` trigger** runs this workflow for qualifying `main` pushes. Preserve registry cleanup behavior and check storage before release: two full images can temporarily exceed Artifact Registry's 0.5 GiB-month billing-account allowance, and unreferenced layers are removed by a daily background process. See [operations](docs/OPERATIONS.md).

## Evaluation limits

The code evaluates predictive errors by chronological quarter and keeps the latest incomplete quarter out of training. It does **not** simulate portfolio returns, transaction costs, taxes, or slippage. Latest-quarter coverage grows as reporting data arrives; public site layouts and anti-bot rules can change. See [modeling](docs/MODELING.md) and [verification](docs/VERIFICATION.md).

## Documentation

- [Architecture and data flow](docs/ARCHITECTURE.md)
- [Seven-stage pipeline and sources](docs/PIPELINE.md)
- [Modeling, evaluation, and limitations](docs/MODELING.md)
- [Terminal screens, filters, and local setup](docs/TERMINAL.md)
- [Operations, deployment, storage, and checks](docs/OPERATIONS.md)
- [Verification record and release gates](docs/VERIFICATION.md)
