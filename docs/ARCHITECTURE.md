# Architecture and data flow

This document describes the repository implementation. The external GCP scheduler and Vercel project settings are not stored here.

```mermaid
flowchart TD
  S1[NSE listings / Kite instruments / NSE archives / Screener.in / earnings] --> P[Python stages 1–5]
  P --> BQ[(BigQuery source tables)]
  BQ --> V[BigQuery training feature view]
  V --> M[Stage 6: chronological evaluation]
  V --> I[Stage 7: current-quarter inference]
  M --> MM[(Model metrics)]
  M --> GCS[(Cloud Storage plots)]
  I --> PR[(Predictions and SHAP values)]
  PR --> API[Next.js server API routes]
  BQ --> API
  MM --> API
  API --> UI[Authenticated terminal]
  O[orchestrator.py] --> P
  O --> M
  O --> I
  O --> LOG[(pipeline.execution_log)]
```

The orchestrator chooses a daily profile with stages 1–5 and 7, or a Saturday profile with all seven. It invokes each script as a subprocess, applies a per-script timeout, and logs status and error output. The Docker image runs `python orchestrator.py --profile auto` by default.

The frontend is a separate Next.js application. Its API routes query BigQuery on the server; users do not connect directly to BigQuery from their browsers. NextAuth credential sign-in gates the terminal routes. Watchlist and saved screener preset routes use BigQuery-backed user data.

The Cloud Build file describes a *release action*: build and push `pipeline:latest`, remove old untagged images, update the Cloud Run Job, and execute it once. A regional `asia-south1` Cloud Build trigger is configured outside the repository for qualifying `main` pushes. External scheduling, access control, billing, and Vercel deployment settings must be checked in their respective consoles.
