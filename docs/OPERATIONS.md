# Operations and release

## Local checks

1. Create an isolated checkout and install pinned Python and frontend dependencies.
2. Run syntax/import checks and frontend lint, TypeScript, and production build.
3. Use a write-intercepted harness for each data stage. A normal script run writes to BigQuery; stage 6 can upload plots to Cloud Storage.
4. Build the same Docker context locally. Inspect its contents for credentials and test artifacts.
5. Review `git diff --check`, changed files, and the exact release commit.

`python orchestrator.py --help` lists profiles; `--script 1` through `--script 7` select a stage. `--profile daily` runs stages 1–5 and 7; `--profile saturday` runs all seven. A direct production run should be planned around source rate limits and BigQuery write capacity.

## Cloud release sequence

The committed `cloudbuild.yaml` builds `pipeline:latest`, pushes it to `asia-south1-docker.pkg.dev/adk-mini-project/quantamental`, deletes old untagged versions, updates `quantamental-daily` in `asia-south1`, and starts one run. This behavior is intentionally documented, not altered. The update and execution affect production data.

The configured Cloud Scheduler job `quantamental-trigger` runs at `0 1 * * 2-6` in `Asia/Kolkata`: 01:00 IST Tuesday through Saturday. The Saturday profile also evaluates models; the weekday profile does not run stage 6.

The Cloud Build trigger is external to this repository and configured in **`asia-south1`**. It watches `main` and includes `*.py`, `requirements.txt`, `Dockerfile`, and `cloudbuild.yaml`; a documentation-only push does not match those file filters. Inspect it with `gcloud builds triggers list --region=asia-south1` (the default/global listing will miss it). Vercel Git deployment is a separate external setting.

Before a manual `gcloud builds submit`, check:

- Current repository size (`gcloud artifacts repositories list --location=asia-south1`) and existing image versions.
- Whether the new build reuses existing image layers. Cleanup occurs **after** push, so it cannot prevent a temporary storage peak if the new layers are duplicated.
- Artifact Registry's free storage is 0.5 GiB-month per billing account, shared with other repositories. Deleting image versions does not immediately delete unreferenced layers; Artifact Registry removes those layers daily. Cloud Build, Cloud Run, BigQuery, and Cloud Storage have separate billing rules.
- The current job revision and a rollback plan. Cleanup can remove an older image before the new job proves healthy.

After release, inspect the Cloud Build result, Artifact Registry versions/size, Cloud Run execution status and logs, the expected BigQuery rows, and the Vercel terminal. A successful build or asynchronous job launch alone does not establish successful ingestion or inference.

## Secrets

Do not put service-account JSON in images, docs, screenshots, or logs. `GOOGLE_APPLICATION_CREDENTIALS` or ADC can be used locally; the frontend server can use `GOOGLE_APPLICATION_CREDENTIALS_JSON` in its hosting environment. `AUTH_SECRET` is a frontend server secret. Verify Git changes for credential files before any push.
