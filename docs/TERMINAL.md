# Terminal screens and filters

The frontend is a Next.js App Router application in `frontend/`. Protected pages live under `src/app/(dashboard)`; the root route redirects to `/dashboard`, and unauthenticated visitors are sent to `/login`.

| Route | UI behavior |
| --- | --- |
| `/dashboard` | Summary cards and top picks from `/api/stocks` |
| `/screener` | Latest predictions joined with current prices from `/api/screener`; browser-side filters, sortable columns, saved presets |
| `/stock/[symbol]` | Symbol detail, available predictions and chart/explanation data |
| `/watchlist` | Named watchlists and tracked symbols |
| `/monitor` | Pipeline and model monitoring views |

## Screener controls

The default filter state is minimum upside **20%**, minimum average target **5%**, maximum risk probability **50%**, with all sectors and no drawdown or reward/risk constraint. Select **Run Screen** after entering criteria.

| Control | Rule used by the browser |
| --- | --- |
| Minimum upside | `predicted_upside_pct × 100` must meet the entered percent |
| Minimum average target | `predicted_avg_pct × 100` must meet the entered percent |
| Maximum risk probability | `risk_probability × 100` must not exceed the entered percent |
| Maximum drawdown | `abs(predicted_downside_pct) × 100` must not exceed the entered percent |
| Minimum reward/risk | `predicted_upside_pct / abs(predicted_downside_pct)` must meet the entered value; zero downside does not pass |
| Sector L2 / L3 | Exact match with the selected sector or sub-sector |

Results initially sort by predicted average return descending. Click a column heading to sort ascending or descending. The percentage/price toggle changes presentation. Saved presets store the filter state through `/api/screener/presets`. The API currently returns the latest prediction for each symbol and joins the latest stored price; its query result uses a one-hour data cache, so the screener is not a live exchange feed.

## Local frontend

Run `npm ci` and `npm run dev` from `frontend/`. Set `AUTH_SECRET` and `GCP_PROJECT_ID` in a local `.env.local`. For BigQuery, set `GOOGLE_APPLICATION_CREDENTIALS_JSON` in the hosting environment or use local Application Default Credentials. Keep all service-account material out of Git. Credential sign-in uses the account records in `src/data/users.json`; this repository does not provide an account-management UI.

Checks: `npm run lint`, `npx tsc --noEmit`, and `npm run build`. The Next.js version has local guidance under `node_modules/next/dist/docs/`; consult it before changing framework code.

## Live demo screens

The [dashboard](assets/dashboard-screen.png), [screener](assets/screener-screen.png), and [sign-in page](assets/login-screen.png) were captured from the public demo flow on 20 December 2026. The demo dashboard and screener API requests returned HTTP 200. Figures in these images are a dated snapshot, not current quotes or investment recommendations.
