# Seven-stage pipeline

| Stage | Main external source | Main result | Verification scope |
| --- | --- | --- | --- |
| 1. Stocks | NSE equity listings; official UDiFF bhavcopy fallback; PR market cap; BSE mapping | Eligible equity universe | Full fetch and forced-403 fallback exercised; BigQuery write intercepted |
| 2. Indices | Public Kite instruments CSV | NSE and BSE index table | Full fetch and parse exercised; write intercepted |
| 3. Technicals | NSE archive prices, with fallback paths | Historical price and refresh-log rows | Source coverage checked; three representative symbols exercised through merge path |
| 4. Fundamentals | Screener.in company pages | Quarterly/annual statements and ratios | Three live company pages and all export paths exercised |
| 5. Earnings timing | NSE board-meeting API; official daily PR archive fallback | Raw notices and quarter-level timing proxies | Full incremental source, forced-403 fallback, and cleaning exercised |
| 6. Training | BigQuery ranking-feature view | Evaluation metrics and plots | Full source view and chronological evaluation exercised |
| 7. Prediction | Same feature view | Predictions and SHAP values | Normal unchanged-data and forced-new-prediction paths exercised |

`technicals.train_data_lagged_ranking_features` is an existing BigQuery view consumed by stages 6 and 7. Its SQL definition and dataset provisioning are not versioned here, so a fresh GCP project cannot reproduce training from this repository alone. The stock universe, latest reporting quarter, and prediction count vary with public source availability.

Stage 4 resumes from the latest available quarter and gives colliding sanitized metric names stable suffixes before BigQuery loading. Stage 3 overlaps recent prices to repair missed trading days. Stage 1's UDiFF fallback retains known listing dates from BigQuery, since the daily file omits that field. Stage 5 uses **board-meeting notices**, not filed earnings figures. Its PR fallback uses the archive date as the notice date and the file's meeting date separately; missing symbol-quarter dates are filled by default calendar dates in the existing methodology. External source HTML/CSV layouts and anti-bot controls can change, so successful local source checks are a point-in-time result rather than a permanent availability guarantee.

For commands and safe release handling, see [operations](OPERATIONS.md). For measured test output, see [verification](VERIFICATION.md).
