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

## Release gates still requiring observation

- A production build/push/storage peak that remains inside the user's cost constraint.
- Cloud Run execution and downstream BigQuery results after release.
- Authenticated UI smoke check with an authorized account and sanitized screenshots.
