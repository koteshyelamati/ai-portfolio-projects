# Dashboard frontend — React + Vite

React 19 + TypeScript single-page dashboard for the [metrics API](../backend/).

![Dashboard showing seven days of hourly orders filtered to region eu-west-1](docs/dashboard.png)

- Metric picker, range presets (1 h / 24 h / 7 d / 30 d), bucket and statistic choice
- Only offers buckets the API accepts for the range (max 2000 points)
- KPI cards (events, total, average, min, max) and an SVG bar chart with a data-table fallback
- Dimension picker (values from `GET /metrics/{name}/dimensions`) filters KPIs and chart; cleared when the metric changes
- Selection lives in the URL (`?metric=orders&range=7d&bucket=hour&stat=sum&dim=region:eu-west-1&live=1`), so views can be shared
- Auto-refresh every 30 s: the next refresh is scheduled only after the last one finished, paused in hidden tabs
- y-axis gridlines on 1-2-5 steps (0, 2, 4 … or 0, 100 … 500), axis widened to the next round tick
- Requests are aborted when the selection changes; a previous metric's data is never shown under a new name
- Loading, error (with the API's field errors), retry and empty states; light and dark themes
- No chart or state library — the bundle is ~72 kB gzipped

## Develop

```bash
# terminal 1: real Lambda handlers on mocked DynamoDB with demo data
cd ../backend && python -m devserver --seed

# terminal 2
npm ci
npm run dev        # http://localhost:5173
npm test           # Vitest + Testing Library
npm run lint && npm run typecheck && npm run build
```

`VITE_API_URL` sets the API base URL (default `http://127.0.0.1:3001`); see `.env.example`.
For AWS, use the stack's `ApiUrl` output and deploy with `AllowedOrigin` set to wherever `dist/` is hosted.

## Layout

```
src/api/         typed client + response types, ApiError with field errors
src/lib/         range presets, formatting, URL selection, nice axis ticks
src/hooks/       useMetricData (abortable summary + series), useDimensions, useAutoRefresh
src/components/  Controls, KpiCards, SeriesChart
src/App.tsx      page: metric list, selection, states
```
