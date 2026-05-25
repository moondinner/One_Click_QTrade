from __future__ import annotations

import os
from typing import Any

import ccxt


def create_exchange(exchange_id: str = "binance", use_testnet: bool = False) -> Any:
    exchange_id = (exchange_id or "").lower()
    if not exchange_id:
        exchange_id = "binance"

    exchange_cls = getattr(ccxt, exchange_id, None)
    if exchange_cls is None:
        raise ValueError(f"Unsupported exchange_id: {exchange_id}")

    params: dict[str, Any] = {
        "enableRateLimit": True,
        "options": {
            # Futures defaultType is common; if spot desired, user can switch.
            "defaultType": "future",
        },
    }

    # Testnet toggle for Binance futures
    if use_testnet and exchange_id == "binance":
        params["options"]["defaultType"] = "future"
        # ccxt handles endpoint in some versions via testnet flag
        params["options"]["testnet"] = True

    api_key = os.getenv("API_KEY")
    api_secret = os.getenv("API_SECRET")

    ex = exchange_cls(params)
    if api_key and api_secret:
        ex.apiKey = api_key
        ex.secret = api_secret

    return ex


def load_api_keys(config: dict[str, Any]) -> tuple[str | None, str | None]:
    key = config.get("apiKey") or os.getenv("API_KEY")
    sec = config.get("apiSecret") or os.getenv("API_SECRET")
    return key, sec


def ensure_precision(ex: Any, symbol: str) -> dict[str, Any]:
    market = ex.market(symbol)
    return {
        "price_to_precision": market.get("precision", {}).get("price"),
        "amount_to_precision": market.get("precision", {}).get("amount"),
        "min_amount": market.get("limits", {}).get("amount", {}).get("min"),
        "min_cost": market.get("limits", {}).get("cost", {}).get("min"),
        "contract_size": market.get("contractSize", 1) or 1,
    }


def price_precision(ex: Any, symbol: str, price: float) -> float:
    m = ex.market(symbol)
    if "precision" in m and "price" in m["precision"]:
        return float(ex.price_to_precision(symbol, price))
    return float(price)


def amount_precision(ex: Any, symbol: str, amount: float) -> float:
    return float(ex.amount_to_precision(symbol, amount))


def set_leverage_and_margin(
    ex: Any,
    symbol: str,
    leverage: int,
    margin_mode: str = "cross",
) -> None:
    # Binance futures: leverage + margin mode.
    if hasattr(ex, "set_leverage"):
        ex.set_leverage(leverage, symbol)

    # Not all exchanges support margin mode.
    if hasattr(ex, "set_margin_mode"):
        try:
            ex.set_margin_mode(margin_mode, symbol)
        except Exception:
            # ignore if not supported / already set
            pass


def fetch_last_price(ex: Any, symbol: str) -> float:
    t = ex.fetch_ticker(symbol)
    return float(t["last"])


def fetch_ohlcv_df(ex: Any, symbol: str, timeframe: str, limit: int = 200):
    ohlcv = ex.fetch_ohlcv(symbol=symbol, timeframe=timeframe, limit=limit)
    return {
        "timestamp": [x[0] for x in ohlcv],
        "open": [x[1] for x in ohlcv],
        "high": [x[2] for x in ohlcv],
        "low": [x[3] for x in ohlcv],
        "close": [x[4] for x in ohlcv],
        "volume": [x[5] for x in ohlcv],
    }

