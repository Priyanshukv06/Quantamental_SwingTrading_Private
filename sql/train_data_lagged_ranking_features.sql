CREATE OR REPLACE VIEW `adk-mini-project.technicals.train_data_lagged_ranking_features`
OPTIONS (
  description = "Feature-engineered training data with lagged features and sector rankings"
) AS
WITH clean_company AS (
  SELECT nse_symbol, Company_Name, sector_classification,
    SPLIT(sector_classification, ' > ')[SAFE_OFFSET(0)] AS sector_l1,
    SPLIT(sector_classification, ' > ')[SAFE_OFFSET(1)] AS sector_l2,
    SPLIT(sector_classification, ' > ')[SAFE_OFFSET(2)] AS sector_l3,
    SPLIT(sector_classification, ' > ')[SAFE_OFFSET(3)] AS sector_l4
  FROM `adk-mini-project.fundamentals.company_info`
),

clean_market_cap AS (
  SELECT nse_symbol, SAFE_CAST(REGEXP_REPLACE(CAST(Market_Cap AS STRING), r'[^\d.-]', '') AS FLOAT64) AS market_cap_cr
  FROM `adk-mini-project.fundamentals.key_ratios`
),

filtered_universe AS (
  SELECT
    nse_symbol,
    Company_Name,
    sector_l1,
    sector_l2,
    sector_l3,
    sector_l4
  FROM clean_company JOIN clean_market_cap USING (nse_symbol)
  WHERE market_cap_cr >= 1000
),

-- 1. FUNDAMENTALS CLEANING
clean_qr AS (
  SELECT
    nse_symbol,
    Period,
    SAFE.PARSE_DATE('%b %Y', REGEXP_REPLACE(TRIM(Period), r'\s*\([^)]*\)\s*$', '')) AS parsed_period,
    LAST_DAY(SAFE.PARSE_DATE('%b %Y', REGEXP_REPLACE(TRIM(Period), r'\s*\([^)]*\)\s*$', '')), MONTH) AS quarter_end,
    SAFE_CAST(REGEXP_REPLACE(CAST(Sales AS STRING), r'[^\d.-]', '') AS FLOAT64) AS sales,
    SAFE_CAST(REGEXP_REPLACE(CAST(Revenue AS STRING), r'[^\d.-]', '') AS FLOAT64) AS revenue_bank,
    SAFE_CAST(REGEXP_REPLACE(CAST(Operating_Profit AS STRING), r'[^\d.-]', '') AS FLOAT64) AS op_profit,
    SAFE_CAST(REGEXP_REPLACE(CAST(Financing_Profit AS STRING), r'[^\d.-]', '') AS FLOAT64) AS fin_profit,
    SAFE_CAST(REGEXP_REPLACE(CAST(Net_Profit AS STRING), r'[^\d.-]', '') AS FLOAT64) AS net_profit,
    SAFE_CAST(REGEXP_REPLACE(CAST(EPS_in_Rs AS STRING), r'[^\d.-]', '') AS FLOAT64) AS eps,
    SAFE_CAST(REGEXP_REPLACE(CAST(Other_Income AS STRING), r'[^\d.-]', '') AS FLOAT64) AS other_income
  FROM `adk-mini-project.fundamentals.quarterly_results`
  WHERE nse_symbol IN (SELECT nse_symbol FROM filtered_universe)
    AND SAFE.PARSE_DATE('%b %Y', REGEXP_REPLACE(TRIM(Period), r'\s*\([^)]*\)\s*$', '')) IS NOT NULL
),

unified_qr AS (
  SELECT *, COALESCE(sales, revenue_bank) AS total_revenue, COALESCE(op_profit, fin_profit) AS total_op_income
  FROM clean_qr
),

-- 2. SHAREHOLDING, CASH FLOWS, & RATIOS CLEANING
clean_sh AS (
  SELECT
    nse_symbol,
    SAFE.PARSE_DATE('%b %Y', REGEXP_REPLACE(TRIM(Period), r'\s*\([^)]*\)\s*$', '')) AS parsed_period,
    SAFE_CAST(REGEXP_REPLACE(CAST(Promoters AS STRING), r'[^\d.-]', '') AS FLOAT64) AS promoters_pct,
    SAFE_CAST(REGEXP_REPLACE(CAST(FIIs AS STRING), r'[^\d.-]', '') AS FLOAT64) AS fiis_pct,
    SAFE_CAST(REGEXP_REPLACE(CAST(DIIs AS STRING), r'[^\d.-]', '') AS FLOAT64) AS diis_pct
  FROM `adk-mini-project.fundamentals.shareholding_quarterly`
  WHERE nse_symbol IN (SELECT nse_symbol FROM filtered_universe)
    AND SAFE.PARSE_DATE('%b %Y', REGEXP_REPLACE(TRIM(Period), r'\s*\([^)]*\)\s*$', '')) IS NOT NULL
),

clean_cf AS (
  SELECT
    nse_symbol,
    SAFE.PARSE_DATE('%b %Y', REGEXP_REPLACE(TRIM(Period), r'\s*\([^)]*\)\s*$', '')) AS parsed_period,
    SAFE_CAST(REGEXP_REPLACE(CAST(Cash_from_Operating_Activity AS STRING), r'[^\d.-]', '') AS FLOAT64) AS cfo
  FROM `adk-mini-project.fundamentals.cash_flows`
  WHERE nse_symbol IN (SELECT nse_symbol FROM filtered_universe)
    AND SAFE.PARSE_DATE('%b %Y', REGEXP_REPLACE(TRIM(Period), r'\s*\([^)]*\)\s*$', '')) IS NOT NULL
),

clean_ratios AS (
  SELECT
    nse_symbol,
    SAFE.PARSE_DATE('%b %Y', REGEXP_REPLACE(TRIM(Period), r'\s*\([^)]*\)\s*$', '')) AS parsed_period,
    SAFE_CAST(REGEXP_REPLACE(CAST(ROCE AS STRING), r'[^\d.-]', '') AS FLOAT64) AS roce_pct,
    SAFE_CAST(REGEXP_REPLACE(CAST(Cash_Conversion_Cycle AS STRING), r'[^\d.-]', '') AS FLOAT64) AS ccc_days
  FROM `adk-mini-project.fundamentals.ratios`
  WHERE nse_symbol IN (SELECT nse_symbol FROM filtered_universe)
    AND SAFE.PARSE_DATE('%b %Y', REGEXP_REPLACE(TRIM(Period), r'\s*\([^)]*\)\s*$', '')) IS NOT NULL
),

base_fundamentals AS (
  SELECT q.*,
    sh.promoters_pct, sh.fiis_pct, sh.diis_pct,
    cf.cfo,
    r.roce_pct, r.ccc_days
  FROM unified_qr q
  LEFT JOIN clean_sh sh USING(nse_symbol, parsed_period)
  LEFT JOIN clean_cf cf USING(nse_symbol, parsed_period)
  LEFT JOIN clean_ratios r USING(nse_symbol, parsed_period)
),

-- 3. WINDOW CALCULATIONS (TTM, Lags, and Carry-Forwards)
lagged_fundamentals AS (
  SELECT *,
    SUM(eps) OVER w3 AS ttm_eps,
    SUM(net_profit) OVER w3 AS ttm_net_profit,
    SUM(total_revenue) OVER w3 AS ttm_revenue,
    COUNT(eps) OVER w3 AS eps_history_count,

    LAG(total_revenue, 1) OVER w_lag AS prev_rev_1q,
    LAG(total_revenue, 4) OVER w_lag AS prev_rev_4q,
    LAG(eps, 4) OVER w_lag AS prev_eps_4q,

    LAST_VALUE(cfo IGNORE NULLS) OVER w_all AS cfo_latest,
    LAST_VALUE(roce_pct IGNORE NULLS) OVER w_all AS roce_latest,
    LAST_VALUE(ccc_days IGNORE NULLS) OVER w_all AS ccc_latest,

    LAG(fiis_pct, 1) OVER w_lag AS prev_fiis_1q,
    LAG(diis_pct, 1) OVER w_lag AS prev_diis_1q,
    LAG(promoters_pct, 1) OVER w_lag AS prev_prom_1q

  FROM base_fundamentals
  WINDOW
    w3 AS (PARTITION BY nse_symbol ORDER BY parsed_period ROWS BETWEEN 3 PRECEDING AND CURRENT ROW),
    w_all AS (PARTITION BY nse_symbol ORDER BY parsed_period ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW),
    w_lag AS (PARTITION BY nse_symbol ORDER BY parsed_period)
),

-- 4. T0 TRADING ALIGNMENT
mapped_t0 AS (
  SELECT f.nse_symbol, f.parsed_period, f.quarter_end,
    MIN(e.result_release_date) AS exact_t0_date
  FROM clean_qr f
  LEFT JOIN `adk-mini-project.earnings.historical_earnings_cleaned` e
    ON f.nse_symbol = e.nse_symbol
    AND e.result_release_date > f.quarter_end
    AND e.result_release_date <= DATE_ADD(f.quarter_end, INTERVAL 90 DAY)
  GROUP BY 1, 2, 3
),

safe_t0 AS (
  SELECT nse_symbol, parsed_period, quarter_end,
    COALESCE(exact_t0_date, CASE WHEN EXTRACT(MONTH FROM parsed_period) = 3 THEN DATE_ADD(quarter_end, INTERVAL 60 DAY) ELSE DATE_ADD(quarter_end, INTERVAL 45 DAY) END) AS t0_date
  FROM mapped_t0
),

windowed_t0 AS (
  SELECT *, LEAD(t0_date) OVER (PARTITION BY nse_symbol ORDER BY parsed_period) AS next_t0_date
  FROM safe_t0
),

t0_trading_days AS (
  SELECT w.*, MIN(CAST(d.date AS DATE)) AS t0_trading_date
  FROM windowed_t0 w
  JOIN `adk-mini-project.technicals.daily_stock_price` d
    ON w.nse_symbol = d.symbol AND CAST(d.date AS DATE) >= w.t0_date
  GROUP BY 1, 2, 3, 4, 5
),

-- 5. DAILY TECHNICALS
daily_tech AS (
  SELECT symbol AS nse_symbol, CAST(date AS DATE) AS date, close, high, low, volume,
    GREATEST(high - low, ABS(high - LAG(close) OVER(PARTITION BY symbol ORDER BY CAST(date AS DATE))), ABS(low - LAG(close) OVER(PARTITION BY symbol ORDER BY CAST(date AS DATE)))) AS true_range,
    CASE WHEN close > LAG(close) OVER(PARTITION BY symbol ORDER BY CAST(date AS DATE)) THEN volume WHEN close < LAG(close) OVER(PARTITION BY symbol ORDER BY CAST(date AS DATE)) THEN -volume ELSE 0 END AS obv_step
  FROM `adk-mini-project.technicals.daily_stock_price`
  WHERE symbol IN (SELECT nse_symbol FROM filtered_universe)
),

rolling_tech_base AS (
  SELECT *,
    AVG(close) OVER(PARTITION BY nse_symbol ORDER BY date ROWS BETWEEN 199 PRECEDING AND CURRENT ROW) AS sma_200,
    AVG(true_range) OVER(PARTITION BY nse_symbol ORDER BY date ROWS BETWEEN 13 PRECEDING AND CURRENT ROW) AS atr_14,
    SUM(obv_step) OVER(PARTITION BY nse_symbol ORDER BY date ROWS UNBOUNDED PRECEDING) AS cumulative_obv,
    LAG(close, 63) OVER(PARTITION BY nse_symbol ORDER BY date) AS close_minus_90d,
    AVG(volume) OVER(PARTITION BY nse_symbol ORDER BY date ROWS BETWEEN 62 PRECEDING AND CURRENT ROW) AS avg_vol_90d
  FROM daily_tech
),

rolling_tech AS (
  SELECT *,
    LAG(cumulative_obv, 63) OVER(PARTITION BY nse_symbol ORDER BY date) AS obv_minus_63d
  FROM rolling_tech_base
),

t0_metrics AS (
  SELECT t.nse_symbol, t.parsed_period, r.close AS t0_close, r.sma_200, r.atr_14, r.cumulative_obv, r.obv_minus_63d, r.close_minus_90d, r.avg_vol_90d
  FROM t0_trading_days t
  JOIN rolling_tech r ON t.nse_symbol = r.nse_symbol AND t.t0_trading_date = r.date
),

forward_targets AS (
  SELECT t.nse_symbol, t.parsed_period,
    MAX(d.high) AS max_high_forward,
    MIN(d.low) AS min_low_forward,
    AVG(d.close) AS avg_close_forward
  FROM t0_trading_days t
  JOIN `adk-mini-project.technicals.daily_stock_price` d
    ON t.nse_symbol = d.symbol
    AND CAST(d.date AS DATE) >= t.t0_trading_date
    AND CAST(d.date AS DATE) < COALESCE(t.next_t0_date, DATE_ADD(t.t0_date, INTERVAL 90 DAY))
  GROUP BY 1, 2
),

-- 6. PRE-RANK MASTER ASSEMBLY (No window ranking functions yet)
pre_rank_assembly AS (
  SELECT
    f.nse_symbol, f.parsed_period, t.t0_trading_date, u.Company_Name, u.sector_l1, u.sector_l2, u.sector_l3, u.sector_l4, f.ttm_revenue,

    -- Targets
    SAFE_DIVIDE(tgt.max_high_forward - m.t0_close, m.t0_close) AS target_max_upside_pct,
    SAFE_DIVIDE(tgt.min_low_forward - m.t0_close, m.t0_close) AS target_max_drawdown_pct,
    SAFE_DIVIDE(tgt.avg_close_forward - m.t0_close, m.t0_close) AS target_avg_price_pct,

    -- Valuation
    CASE WHEN f.eps_history_count = 4 AND f.ttm_eps > 0 THEN m.t0_close / f.ttm_eps ELSE NULL END AS historical_pe,
    CASE WHEN f.eps_history_count = 4 AND f.ttm_eps > 0 THEN (m.t0_close / f.ttm_eps) * f.ttm_net_profit ELSE NULL END AS historical_market_cap,
    SAFE_DIVIDE(
      (CASE WHEN f.eps_history_count = 4 AND f.ttm_eps > 0 THEN m.t0_close / f.ttm_eps ELSE NULL END),
      (SAFE_DIVIDE(f.eps - f.prev_eps_4q, ABS(f.prev_eps_4q)) * 100)
    ) AS historical_peg,
    SAFE_DIVIDE(
      (CASE WHEN f.eps_history_count = 4 AND f.ttm_eps > 0 THEN (m.t0_close / f.ttm_eps) * f.ttm_net_profit ELSE NULL END),
      f.ttm_revenue
    ) AS historical_ps,

    -- Base Fundamentals
    SAFE_DIVIDE(f.total_op_income, f.total_revenue) AS op_margin_pct,
    SAFE_DIVIDE(f.net_profit, f.total_revenue) AS net_profit_margin_pct,
    SAFE_DIVIDE(f.total_revenue - f.prev_rev_4q, ABS(f.prev_rev_4q)) AS rev_growth_yoy,
    SAFE_DIVIDE(f.eps - f.prev_eps_4q, ABS(f.prev_eps_4q)) AS eps_growth_yoy,

    -- Institutional Momentum (Smart Money Tracker)
    (f.fiis_pct - f.prev_fiis_1q) AS fii_change_qoq,
    (f.diis_pct - f.prev_diis_1q) AS dii_change_qoq,
    (f.promoters_pct - f.prev_prom_1q) AS promoter_change_qoq,

    -- Earnings Quality & Liquidity
    SAFE_DIVIDE(f.cfo_latest, f.ttm_net_profit) AS cfo_to_net_profit_ratio,
    f.ccc_latest AS cash_conversion_cycle_days,
    f.roce_latest AS roce_pct,

    -- Technicals
    SAFE_DIVIDE(m.t0_close - m.sma_200, m.sma_200) AS dist_from_200sma,
    SAFE_DIVIDE(m.atr_14, m.t0_close) AS natr_14d,
    SAFE_DIVIDE(m.cumulative_obv - m.obv_minus_63d, 63 * m.avg_vol_90d) AS obv_90d_slope_norm,
    SAFE_DIVIDE(m.t0_close - m.close_minus_90d, m.close_minus_90d) AS return_90d,
    m.t0_close

  FROM lagged_fundamentals f
  JOIN filtered_universe u ON f.nse_symbol = u.nse_symbol
  JOIN t0_trading_days t ON f.nse_symbol = t.nse_symbol AND f.parsed_period = t.parsed_period
  JOIN t0_metrics m ON f.nse_symbol = m.nse_symbol AND f.parsed_period = m.parsed_period
  LEFT JOIN forward_targets tgt ON f.nse_symbol = tgt.nse_symbol AND f.parsed_period = tgt.parsed_period
),

-- 7. PERIOD-SPECIFIC RANKINGS (Calculated on current period, which leaks if used directly)
current_period_ranks AS (
  SELECT
    nse_symbol,
    parsed_period,
    PERCENT_RANK() OVER (PARTITION BY parsed_period ORDER BY return_90d ASC) AS rs_90d_percentile_raw,
    PERCENT_RANK() OVER (PARTITION BY parsed_period, sector_l2 ORDER BY net_profit_margin_pct ASC) AS npm_sector_l2_percentile_raw,
    PERCENT_RANK() OVER (PARTITION BY parsed_period, sector_l2 ORDER BY rev_growth_yoy ASC) AS rev_growth_yoy_l2_percentile_raw,
    PERCENT_RANK() OVER (PARTITION BY parsed_period, sector_l2 ORDER BY roce_pct ASC) AS roce_sector_l2_percentile_raw
  FROM pre_rank_assembly
),

-- 8. THE UNIFORM LAG (Shift rankings by 1 quarter to ensure strict PIT compliance)
lagged_ranks AS (
  SELECT
    nse_symbol,
    parsed_period,
    LAG(rs_90d_percentile_raw) OVER (PARTITION BY nse_symbol ORDER BY parsed_period) AS rs_90d_percentile,
    LAG(npm_sector_l2_percentile_raw) OVER (PARTITION BY nse_symbol ORDER BY parsed_period) AS npm_sector_l2_percentile,
    LAG(rev_growth_yoy_l2_percentile_raw) OVER (PARTITION BY nse_symbol ORDER BY parsed_period) AS rev_growth_yoy_l2_percentile,
    LAG(roce_sector_l2_percentile_raw) OVER (PARTITION BY nse_symbol ORDER BY parsed_period) AS roce_sector_l2_percentile
  FROM current_period_ranks
)

-- 9. FINAL CLEAN OUTPUT
SELECT
  p.*,
  lr.rs_90d_percentile,
  lr.npm_sector_l2_percentile,
  lr.rev_growth_yoy_l2_percentile,
  lr.roce_sector_l2_percentile
FROM pre_rank_assembly p
LEFT JOIN lagged_ranks lr ON p.nse_symbol = lr.nse_symbol AND p.parsed_period = lr.parsed_period
ORDER BY p.nse_symbol, p.t0_trading_date;
