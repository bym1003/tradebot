# Agent Notes: Standalone Judgment Models

This workspace now has one standalone model track. Keep it independent from the stable trading bot core.

## Hard Constraint

- Do not modify `scripts/trade_bot.py`.
- Do not modify `scripts/monitor_server.py`.
- All prediction logic must run as sidecar processes.

## Sidecar 1: Market Prediction Engine

### Files

- `scripts/market_predictor.py`
- `scripts/prediction_server.py`
- `templates/prediction_dashboard.html`
- `logs/prediction_history.jsonl`
- `requirements_math.txt`

### Signal Logic

- Inputs per symbol: latest 1000 candles (`BTCUSDT`, `ETHUSDT`, `SOLUSDT` by default).
- Kalman Filter: 1D smoothing with `numpy` (lag-reduced trend baseline).
- Hurst Exponent:
  - `> 0.60`: trending regime.
  - `< 0.50`: mean-reverting regime.
- Rolling Z-Score:
  - `>= 2.0`: overbought.
  - `<= -2.0`: oversold.

### Action Rules

- `LONG_CONFIRMED`: `real_price > kalman_price` and `hurst > 0.60`.
- `SHORT_CONFIRMED`: `real_price < kalman_price` and `hurst > 0.60`.
- `MEAN_REVERT_SHORT`: `z_score >= 2.0` and `hurst < 0.50`.
- `MEAN_REVERT_LONG`: `z_score <= -2.0` and `hurst < 0.50`.
- Else: `NEUTRAL`.

### Runtime Commands

```powershell
python scripts/market_predictor.py --interval 15
python scripts/prediction_server.py --host 127.0.0.1 --port 8001
```

Open dashboard:

- `http://127.0.0.1:8001/`

API:

- `GET /api/predictions?symbol=BTCUSDT&limit=500`

### Bitget .env Integration

- `.env` path used by current loader: `D:\multAgent\.env`
- Required keys:
  - `BITGET_API_KEY`
  - `BITGET_SECRET_KEY`
  - `BITGET_PASSPHRASE`
- One-click launcher:
  - `start_prediction_sidecar.bat`
  - It validates `.env` fields before starting sidecar processes.
