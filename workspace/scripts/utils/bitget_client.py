"""
OPENCLAW — Bitget API 連接器

使用 REST API 連接 Bitget 交易所。
所有金鑰從 .env 讀取，絕不硬編碼。
"""
import hmac
import hashlib
import base64
import time
import json
import requests
from typing import Optional, Dict, List, Any

import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', '..'))
from workspace.scripts.utils.load_env import load_dotenv, require_key


# ============================================================
# Bitget API v2 Client
# ============================================================

class BitgetClient:
    """Bitget REST API v2 客戶端"""

    BASE_URL = "https://api.bitget.com"

    def __init__(self):
        load_dotenv()
        self._api_key = require_key("BITGET_API_KEY")
        self._secret_key = require_key("BITGET_SECRET_KEY")
        self._passphrase = require_key("BITGET_PASSPHRASE")
        self._session = requests.Session()

    # --- Auth ---
    def _sign(self, timestamp: str, method: str, path: str, body: str = "") -> str:
        message = timestamp + method.upper() + path + body
        mac = hmac.new(
            self._secret_key.encode("utf-8"),
            message.encode("utf-8"),
            hashlib.sha256,
        )
        return base64.b64encode(mac.digest()).decode("utf-8")

    def _headers(self, method: str, path: str, body: str = "") -> dict:
        ts = str(int(time.time() * 1000))
        sign = self._sign(ts, method, path, body)
        return {
            "ACCESS-KEY": self._api_key,
            "ACCESS-SIGN": sign,
            "ACCESS-TIMESTAMP": ts,
            "ACCESS-PASSPHRASE": self._passphrase,
            "Content-Type": "application/json",
            "locale": "zh-TW",
        }

    # --- HTTP Methods ---
    def _get(self, path: str, params: Optional[dict] = None) -> dict:
        if params:
            query = "&".join(f"{k}={v}" for k, v in params.items() if v is not None)
            full_path = f"{path}?{query}" if query else path
        else:
            full_path = path

        headers = self._headers("GET", full_path)
        resp = self._session.get(self.BASE_URL + full_path, headers=headers, timeout=10)
        resp.raise_for_status()
        return resp.json()

    def _post(self, path: str, data: dict) -> dict:
        body = json.dumps(data)
        headers = self._headers("POST", path, body)
        resp = self._session.post(self.BASE_URL + path, headers=headers, data=body, timeout=10)
        resp.raise_for_status()
        return resp.json()

    # ============================================================
    # Public Market Data (No Auth Required)
    # ============================================================

    def get_ticker(self, symbol: str = "BTCUSDT", product_type: str = "USDT-FUTURES") -> dict:
        """取得即時行情"""
        return self._get("/api/v2/mix/market/ticker", {
            "symbol": symbol,
            "productType": product_type,
        })

    def get_candles(self, symbol: str = "BTCUSDT", granularity: str = "15m",
                    limit: int = 100, product_type: str = "USDT-FUTURES") -> dict:
        """取得 K 線數據"""
        return self._get("/api/v2/mix/market/candles", {
            "symbol": symbol,
            "productType": product_type,
            "granularity": granularity,
            "limit": str(limit),
        })

    # ============================================================
    # Account (Auth Required)
    # ============================================================

    def get_account(self, symbol: str = "BTCUSDT", product_type: str = "USDT-FUTURES",
                    margin_coin: str = "USDT") -> dict:
        """取得合約帳戶資訊"""
        return self._get("/api/v2/mix/account/account", {
            "symbol": symbol,
            "productType": product_type,
            "marginCoin": margin_coin,
        })

    def get_accounts_list(self, product_type: str = "USDT-FUTURES") -> dict:
        """取得所有合約帳戶列表"""
        return self._get("/api/v2/mix/account/accounts", {
            "productType": product_type,
        })

    # ============================================================
    # Position (Auth Required)
    # ============================================================

    def get_positions(self, product_type: str = "USDT-FUTURES",
                      margin_coin: str = "USDT") -> dict:
        """取得所有持倉"""
        return self._get("/api/v2/mix/position/all-position", {
            "productType": product_type,
            "marginCoin": margin_coin,
        })

    def get_single_position(self, symbol: str = "BTCUSDT",
                            product_type: str = "USDT-FUTURES",
                            margin_coin: str = "USDT") -> dict:
        """取得單一持倉"""
        return self._get("/api/v2/mix/position/single-position", {
            "symbol": symbol,
            "productType": product_type,
            "marginCoin": margin_coin,
        })

    # ============================================================
    # Orders (Auth Required)
    # ============================================================

    def place_order(self, symbol: str, side: str, order_type: str,
                    size: str, price: Optional[str] = None,
                    product_type: str = "USDT-FUTURES",
                    margin_coin: str = "USDT",
                    margin_mode: str = "crossed",
                    trade_side: str = "open") -> dict:
        """下單"""
        data = {
            "symbol": symbol,
            "productType": product_type,
            "marginMode": margin_mode,
            "marginCoin": margin_coin,
            "side": side,         # "buy" or "sell"
            "orderType": order_type,  # "limit" or "market"
            "size": size,
            "tradeSide": trade_side,  # "open" or "close"
        }
        if price and order_type == "limit":
            data["price"] = price
        return self._post("/api/v2/mix/order/place-order", data)

    def get_open_orders(self, product_type: str = "USDT-FUTURES") -> dict:
        """取得未成交訂單"""
        return self._get("/api/v2/mix/order/orders-pending", {
            "productType": product_type,
        })

    def get_history_orders(self, symbol: str = "BTCUSDT",
                           product_type: str = "USDT-FUTURES",
                           limit: int = 20) -> dict:
        """取得歷史訂單"""
        return self._get("/api/v2/mix/order/orders-history", {
            "symbol": symbol,
            "productType": product_type,
            "limit": str(limit),
        })

    # ============================================================
    # Convenience Methods
    # ============================================================

    def get_btc_price(self) -> Optional[float]:
        """快速取得 BTC 最新價"""
        try:
            result = self.get_ticker("BTCUSDT")
            if result.get("code") == "00000":
                return float(result["data"][0]["lastPr"])
        except Exception as e:
            print(f"[bitget] ❌ 取得價格失敗: {e}")
        return None

    def get_account_summary(self) -> dict:
        """取得帳戶摘要"""
        try:
            result = self.get_account("BTCUSDT")
            if result.get("code") == "00000":
                data = result["data"]
                return {
                    "margin_coin": data.get("marginCoin", "USDT"),
                    "equity": float(data.get("accountEquity", 0)),
                    "available": float(data.get("crossedMaxAvailable", 0)),
                    "unrealized_pnl": float(data.get("unrealizedPL", 0)),
                    "used_margin": float(data.get("crossedMarginUsed", 0)),
                }
        except Exception as e:
            print(f"[bitget] ❌ 取得帳戶失敗: {e}")
        return {}


# ============================================================
# Quick Test
# ============================================================

if __name__ == "__main__":
    client = BitgetClient()

    print("=" * 50)
    print("🦀 OPENCLAW — Bitget 連線測試")
    print("=" * 50)

    # Test 1: BTC Price
    price = client.get_btc_price()
    if price:
        print(f"✅ BTC/USDT 即時價格: ${price:,.2f}")
    else:
        print("❌ 無法取得 BTC 價格")

    # Test 2: Account
    account = client.get_account_summary()
    if account:
        print(f"✅ 帳戶權益: {account['equity']:.2f} {account['margin_coin']}")
        print(f"   可用餘額: {account['available']:.2f}")
        print(f"   未實現損益: {account['unrealized_pnl']:.2f}")
    else:
        print("❌ 無法取得帳戶資訊（可能需要合約帳戶）")

    # Test 3: Positions
    try:
        pos_result = client.get_positions()
        if pos_result.get("code") == "00000":
            positions = pos_result.get("data", [])
            if positions:
                print(f"✅ 持倉數量: {len(positions)}")
                for p in positions:
                    print(f"   {p.get('symbol')} | {p.get('holdSide')} | 數量:{p.get('total')} | PnL:{p.get('unrealizedPL')}")
            else:
                print("✅ 目前無持倉")
        else:
            print(f"⚠️ 持倉查詢: {pos_result.get('msg', 'unknown')}")
    except Exception as e:
        print(f"❌ 持倉查詢失敗: {e}")

    print("=" * 50)
