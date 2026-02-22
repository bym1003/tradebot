from __future__ import annotations

import argparse
import json
import os
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from workspace.scripts.bitget_client import BitgetClient


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _safe_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except Exception:
        return default


@dataclass
class PredictionConfig:
    symbols: list[str]
    granularity: str = "15m"
    candles_limit: int = 1000
    loop_interval: int = 15
    hurst_max_lag: int = 120
    zscore_window: int = 120
    process_variance: float = 1e-3
    measurement_variance: float = 4.0


class HighFreqPredictor:
    def __init__(self, config: PredictionConfig, output_path: Path):
        self.config = config
        self.output_path = output_path
        self.output_path.parent.mkdir(parents=True, exist_ok=True)
        self.client = BitgetClient()

    @staticmethod
    def _kalman_filter_1d(
        prices: np.ndarray, process_variance: float, measurement_variance: float
    ) -> np.ndarray:
        n = len(prices)
        filtered = np.zeros(n, dtype=float)
        error_cov = np.zeros(n, dtype=float)

        filtered[0] = prices[0]
        error_cov[0] = 1.0

        for i in range(1, n):
            pred_price = filtered[i - 1]
            pred_error_cov = error_cov[i - 1] + process_variance

            kalman_gain = pred_error_cov / (pred_error_cov + measurement_variance)
            filtered[i] = pred_price + kalman_gain * (prices[i] - pred_price)
            error_cov[i] = (1.0 - kalman_gain) * pred_error_cov

        return filtered

    @staticmethod
    def _hurst_exponent(prices: np.ndarray, max_lag: int = 120) -> float:
        if len(prices) < 120:
            return float("nan")

        max_lag = min(max_lag, len(prices) // 2)
        lag_std_pairs: list[tuple[int, float]] = []

        for lag in range(2, max_lag + 1):
            diffs = prices[lag:] - prices[:-lag]
            std = np.std(diffs)
            if std > 1e-12:
                lag_std_pairs.append((lag, std))

        if len(lag_std_pairs) < 10:
            return float("nan")

        lags = np.log(np.array([pair[0] for pair in lag_std_pairs], dtype=float))
        tau = np.log(np.array([pair[1] for pair in lag_std_pairs], dtype=float))
        slope, _ = np.polyfit(lags, tau, 1)
        return float(np.clip(slope, 0.0, 1.5))

    @staticmethod
    def _rolling_z_score(prices: np.ndarray, window: int = 120) -> float:
        use_window = min(window, len(prices))
        if use_window < 10:
            return 0.0
        tail = prices[-use_window:]
        mean = float(np.mean(tail))
        std = float(np.std(tail, ddof=1))
        if std <= 1e-12:
            return 0.0
        return float((prices[-1] - mean) / std)

    @staticmethod
    def _action_from_signals(real_price: float, kalman_price: float, hurst: float, z_score: float) -> str:
        trend_ready = np.isfinite(hurst) and hurst > 0.60
        mean_reverting = np.isfinite(hurst) and hurst < 0.50

        if real_price > kalman_price and trend_ready and z_score < 2.6:
            return "LONG_CONFIRMED"
        if real_price < kalman_price and trend_ready and z_score > -2.6:
            return "SHORT_CONFIRMED"
        if z_score >= 2.0 and mean_reverting:
            return "MEAN_REVERT_SHORT"
        if z_score <= -2.0 and mean_reverting:
            return "MEAN_REVERT_LONG"
        return "NEUTRAL"

    @staticmethod
    def _regime_from_hurst(hurst: float) -> str:
        if not np.isfinite(hurst):
            return "UNKNOWN"
        if hurst > 0.60:
            return "TRENDING"
        if hurst < 0.50:
            return "MEAN_REVERTING"
        return "MIXED"

    def _fetch_close_prices(self, symbol: str) -> tuple[np.ndarray, int]:
        payload = self.client.get_candles(
            symbol=symbol,
            granularity=self.config.granularity,
            limit=self.config.candles_limit,
        )
        if payload.get("code") != "00000":
            raise RuntimeError(f"Bitget error for {symbol}: {payload.get('msg', 'unknown')}")

        rows = payload.get("data", [])
        if not rows:
            raise RuntimeError(f"No candle data for {symbol}")

        parsed = []
        for row in rows:
            if not isinstance(row, (list, tuple)) or len(row) < 5:
                continue
            ts = int(row[0])
            close = _safe_float(row[4], default=float("nan"))
            if np.isfinite(close):
                parsed.append((ts, close))

        if len(parsed) < 50:
            raise RuntimeError(f"Insufficient clean candles for {symbol}: {len(parsed)}")

        parsed.sort(key=lambda item: item[0])
        timestamps = [item[0] for item in parsed]
        closes = np.array([item[1] for item in parsed], dtype=float)
        return closes, timestamps[-1]

    def _build_prediction(self, symbol: str) -> dict[str, Any]:
        closes, candle_ts = self._fetch_close_prices(symbol)
        kalman_series = self._kalman_filter_1d(
            prices=closes,
            process_variance=self.config.process_variance,
            measurement_variance=self.config.measurement_variance,
        )
        real_price = float(closes[-1])
        kalman_price = float(kalman_series[-1])
        hurst = self._hurst_exponent(closes, max_lag=self.config.hurst_max_lag)
        z_score = self._rolling_z_score(closes, window=self.config.zscore_window)
        action = self._action_from_signals(real_price, kalman_price, hurst, z_score)
        regime = self._regime_from_hurst(hurst)

        now_ms = int(time.time() * 1000)
        return {
            "timestamp": now_ms,
            "timestamp_iso": _utc_now_iso(),
            "symbol": symbol,
            "granularity": self.config.granularity,
            "candles_used": int(len(closes)),
            "candle_timestamp": int(candle_ts),
            "real_price": real_price,
            "kalman_price": kalman_price,
            "hurst": None if not np.isfinite(hurst) else float(hurst),
            "z_score": float(z_score),
            "price_above_kalman": bool(real_price > kalman_price),
            "regime": regime,
            "predicted_action": action,
        }

    def _append_line(self, item: dict[str, Any]) -> None:
        with self.output_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(item, ensure_ascii=False) + "\n")

    def run_cycle(self) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        for symbol in self.config.symbols:
            try:
                prediction = self._build_prediction(symbol)
                self._append_line(prediction)
                results.append(prediction)
            except Exception as e:
                err = {
                    "timestamp": int(time.time() * 1000),
                    "timestamp_iso": _utc_now_iso(),
                    "symbol": symbol,
                    "error": str(e),
                    "predicted_action": "ERROR",
                }
                self._append_line(err)
                results.append(err)
        return results

    def loop_forever(self) -> None:
        print(f"[predictor] output: {self.output_path}")
        print(f"[predictor] symbols: {self.config.symbols}")
        print(f"[predictor] interval: {self.config.loop_interval}s")
        while True:
            started = time.time()
            results = self.run_cycle()
            ok = sum(1 for row in results if "error" not in row)
            print(f"[predictor] cycle complete: {ok}/{len(results)} symbols")
            elapsed = time.time() - started
            sleep_s = max(0.0, self.config.loop_interval - elapsed)
            time.sleep(sleep_s)


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Standalone Market Prediction Engine sidecar.")
    parser.add_argument("--symbols", default="BTCUSDT,ETHUSDT,SOLUSDT")
    parser.add_argument("--granularity", default="15m")
    parser.add_argument("--limit", type=int, default=1000)
    parser.add_argument("--interval", type=int, default=15)
    parser.add_argument(
        "--output",
        default=str(Path(__file__).resolve().parents[1] / "logs" / "prediction_history.jsonl"),
    )
    parser.add_argument("--once", action="store_true", help="Run one cycle and exit.")
    return parser.parse_args()


def main() -> None:
    args = _parse_args()
    symbols = [s.strip().upper() for s in args.symbols.split(",") if s.strip()]
    config = PredictionConfig(
        symbols=symbols,
        granularity=args.granularity,
        candles_limit=max(50, args.limit),
        loop_interval=max(3, args.interval),
    )
    predictor = HighFreqPredictor(config=config, output_path=Path(args.output))
    if args.once:
        rows = predictor.run_cycle()
        print(json.dumps(rows, ensure_ascii=False, indent=2))
        return
    predictor.loop_forever()


if __name__ == "__main__":
    main()
