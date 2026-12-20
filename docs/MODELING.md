# Modeling and evaluation

## Targets and models

The training and prediction scripts read the existing BigQuery `technicals.train_data_lagged_ranking_features` view. They use sector categories and numeric market/fundamental/ranking features. Stage 7 fits three LightGBM regressors for maximum upside, maximum drawdown, and average price/return targets, plus a LightGBM risk classifier. It publishes the latest inference-quarter results and SHAP feature contributions for changed rows.

The newest quarter is treated as inference data; incomplete or unlabeled rows are excluded from historical training. Stage 6 evaluates using past-to-future quarter splits and a held-out blind quarter. The risk decision threshold is selected using validation data rather than blind-test labels.

## What the numbers mean

Predicted upside, downside, and average percentages are model estimates relative to the input T0 price. `risk_probability` is a classifier output. A filter or threshold changes which rows appear in the terminal; it does not guarantee a realized return or a calibrated probability.

The isolated verification run reported blind-test mean absolute errors of **0.1373** (upside), **0.0747** (drawdown), and **0.0970** (average target), with risk PR-AUC **0.4221**. These are target-scale fractions, not percentage-point portfolio returns. The risk model was weak in that run (macro-F1 about **0.30** at the validation-derived threshold), and MAPE was unstable near zero targets. Treat these as a local diagnostic snapshot, not production or investment performance.

## Methodological limits

- There is no executed-trade ledger, portfolio construction, walk-forward trading simulation, slippage, brokerage, transaction tax, or realized P&L calculation in this repository.
- Chronological splitting reduces one class of look-ahead error. The upstream BigQuery feature-view SQL is not versioned here, so point-in-time feature availability cannot be fully audited from this repository alone.
- The universe is built from current public listings; historical delistings and survivorship effects are not established as handled.
- Prediction coverage depends on earnings and fundamentals availability. A quarter with a small set of available companies should not be presented as full-market coverage.
- The earnings stage uses board-meeting notices as a timing proxy and fills missing dates with defaults. Those dates are not independently verified result-filing dates.
- Source outages, missing prices, and model drift can affect results after deployment.

See [pipeline](PIPELINE.md) and [verification](VERIFICATION.md) for implementation scope.
