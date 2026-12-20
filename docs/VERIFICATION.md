# Verification record

This record summarizes the isolated seven-stage check performed before this documentation update. The test used a duplicate Docker image, public live sources, and read-only BigQuery queries. BigQuery writes, table changes, and Cloud Storage uploads were intercepted; **production write permissions and Cloud Run network behavior were not proven by the test**.

| Stage | Observed local output |
| --- | --- |
| Stocks | 1,519 eligible stocks prepared from a full public source fetch |
| Indices | 230 records prepared: 140 NSE and 90 BSE |
| Technicals | NSE archive coverage for 3,587 symbols; RELIANCE/TCS/INFY sample produced 36 price rows and 3 log rows through the intercepted merge path |
| Fundamentals | RELIANCE/TCS/INFY parsed live; 39 quarterly rows and all 11 export paths reached intercepted writes |
| Earnings | 5,434 live source records in the incremental fetch; 140,571 raw and 101,616 cleaned rows prepared in the local full processing path |
| Training | 18,656 view rows read; 13,923 train/validation and 2,979 blind-test rows after excluding incomplete targets; 20 metric rows and 4 plot uploads intercepted |
| Prediction | 18,656 view rows read; normal run skipped unchanged predictions; a forced-new local history case prepared 50 predictions and 5,000 SHAP rows for intercepted upload |

Five focused failure-path tests, Python syntax checks, Docker imports, and a duplicate image build passed. In the release checkout, `npm run lint`, `npx tsc --noEmit`, and `npm run build` passed after targeted frontend repairs. The build no longer calls BigQuery while pre-rendering the screener route. These counts are a snapshot of the sources and BigQuery view at test time; they are not permanent output targets. The original project checkout remained unchanged during this check.

## First production run and corrective tests

The first automatic regional Cloud Build for commit `bd9102e` succeeded, but its Cloud Run execution failed three stages: stock-list source 403, a fundamentals BigQuery field collision, and board-meeting API 403. Indices, technical prices, and prediction generation succeeded; prediction stage wrote 50 rows and 5,000 SHAP rows. The overall job correctly reported failure.

The follow-up candidate adds an official NSE UDiFF stock-list fallback, unique BigQuery field names for Screener metric collisions, and an official NSE PR board-meeting fallback. With web sources forcibly returning 403 and all writes intercepted, the stock stage prepared **1,536** rows; the earnings stage prepared **143,397 raw** and **102,185 cleaned** rows. A three-company fundamentals run reached its intercepted export paths. Seven local regression tests passed. These tests still do not prove production writes.

## Released Cloud Run run

The release image `sha256:ee5ccfdac19d2f5e5b404a2bd9e02465122799f2695df3a9fc0e940d240b9154` ran as `quantamental-daily-9khbp` on 20 December 2026. Cloud Run marked the execution **successful** after 1h 4m 54s. All six scheduled weekday stages are `SUCCESS` in `pipeline.execution_log`:

| Stage | Production observation |
| --- | --- |
| Stocks | 1,519 equities passed the existing market-cap filter and were written to `stocks.all_listed_stocks`. |
| Indices | Completed and refreshed 230 NSE/BSE records. |
| Technicals | Wrote 1,160 price rows and 1,519 refresh logs; 1,518/1,519 symbols were current to the 18 December market date. |
| Fundamentals | Completed in 3,203 seconds; 1,442 success status rows were recorded on the run date. |
| Earnings timing | Wrote 140,571 raw notice rows and 101,616 cleaned timing-proxy rows. |
| Prediction | Wrote 1,294 new or updated predictions and 129,400 SHAP rows. |

Stage 6 (`6_model_train.py`) is scheduled only in the Saturday profile. Its isolated evaluation path passed, but a production Saturday run of this release has not yet been observed. The cloud execution does not prove future source availability or realized trading returns.

The live public demo signed in successfully and returned HTTP 200 for `/api/stocks`, `/api/screener`, and `/api/screener/presets`; its screener displayed 163 results at capture time. [Dashboard](assets/dashboard-screen.png), [screener](assets/screener-screen.png), and [login](assets/login-screen.png) screenshots are dated 20 December 2026.

The registry held one tagged `pipeline:latest` image after cleanup, but reported 717 MB shortly after the release; layer garbage collection is asynchronous. The original Cloud Build cleanup and GCP scheduling settings were preserved. Registry usage and billing should be read from the account's actual Billing report rather than inferred from this point-in-time size.
