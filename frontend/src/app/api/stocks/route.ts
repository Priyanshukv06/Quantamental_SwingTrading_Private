import { NextResponse } from 'next/server';
import { queryBigQuery } from '@/lib/bigquery';

interface PredictionRow {
  nse_symbol: string;
  stock_name: string;
  sector_l1: string;
  sector_l2: string;
  prediction_date: string;
  price_on_t0_inr: number;
  predicted_upside_pct: number;
  predicted_downside_pct: number;
  predicted_avg_pct: number;
  risk_probability: number;
  risk_flag_aggressive_0_45: number;
  risk_flag_balanced_0_50: number;
  risk_flag_lenient_0_55: number;
}

type RiskProfile = 'aggressive' | 'balanced' | 'lenient';
const riskFields: Record<RiskProfile, keyof Pick<PredictionRow,
  'risk_flag_aggressive_0_45' | 'risk_flag_balanced_0_50' | 'risk_flag_lenient_0_55'>> = {
  aggressive: 'risk_flag_aggressive_0_45',
  balanced: 'risk_flag_balanced_0_50',
  lenient: 'risk_flag_lenient_0_55',
};

export async function GET(request: Request) {
  try {
    const { searchParams } = new URL(request.url);
    const limit = parseInt(searchParams.get('limit') || '50', 10);
    const requestedProfile = searchParams.get('riskProfile') || 'balanced';
    const riskProfile: RiskProfile = requestedProfile in riskFields ? requestedProfile as RiskProfile : 'balanced';

    // 1. Get latest predictions
    const latestPredictionsQuery = `
      WITH RankedPredictions AS (
        SELECT 
          *,
          ROW_NUMBER() OVER (PARTITION BY nse_symbol ORDER BY prediction_date DESC) as rn
        FROM \`adk-mini-project.predictions.daily_inference_results\`
      )
      SELECT 
        nse_symbol,
        stock_name,
        sector_l1,
        sector_l2,
        CAST(prediction_date as STRING) as prediction_date,
        price_on_t0_inr,
        predicted_upside_pct,
        predicted_downside_pct,
        predicted_avg_pct,
        risk_probability,
        risk_flag_aggressive_0_45,
        risk_flag_balanced_0_50,
        risk_flag_lenient_0_55
      FROM RankedPredictions
      WHERE rn = 1
    `;

    const predictions = await queryBigQuery<PredictionRow>(latestPredictionsQuery);

    // 2. Get actual last pipeline run date from execution_log (always accurate)
    const lastRunQuery = `
      SELECT CAST(MAX(run_date) AS STRING) as last_run_date
      FROM \`adk-mini-project.pipeline.execution_log\`
      WHERE status = 'SUCCESS'
    `;
    const lastRunResult = await queryBigQuery<{ last_run_date: string | null }>(lastRunQuery);

    // 3. Calculate stats
    const total = predictions.length;
    let passing = 0;
    let totalUpside = 0;

    const filtered = predictions.filter((p) => {
      // Basic filter for "top picks": balanced risk == 0, avg upside > 0
      const isPassing = p[riskFields[riskProfile]] === 0 && p.predicted_avg_pct > 0.05;
      if (isPassing) {
        passing++;
        totalUpside += p.predicted_upside_pct;
      }
      return isPassing;
    });

    // Sort by predicted average return DESC
    filtered.sort((a, b) => b.predicted_avg_pct - a.predicted_avg_pct);

    // Parse the last run date safely
    let lastRunDisplay = 'N/A';
    if (lastRunResult.length > 0 && lastRunResult[0].last_run_date) {
      const dateStr = String(lastRunResult[0].last_run_date);
      const parts = dateStr.split('-');
      if (parts.length === 3) {
        lastRunDisplay = `${parseInt(parts[1])}/${parseInt(parts[2])}/${parts[0]}`;
      } else {
        lastRunDisplay = dateStr;
      }
    }

    const stats = {
      total,
      passing,
      avgUpside: passing > 0 ? totalUpside / passing : 0,
      lastRun: lastRunDisplay
    };

    return NextResponse.json({
      stats,
      stocks: filtered.slice(0, limit)
    });

  } catch (error) {
    console.error('API Error:', error);
    return NextResponse.json({ error: 'Failed to fetch stocks data' }, { status: 500 });
  }
}
