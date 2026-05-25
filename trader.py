from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any


@dataclass
class OrderResult:
    order_ids: list[str]
    raw: list[dict[str, Any]]


def _round_price(ex: Any, symbol: str, price: float, mode: str = "auto") -> float:
    # prefer ccxt built-ins
    if hasattr(ex, "price_to_precision"):
        try:
            return float(ex.price_to_precision(symbol, price))
        except Exception:
            pass
    return float(price)


def _round_amount(ex: Any, symbol: str, amount: float) -> float:
    if hasattr(ex, "amount_to_precision"):
        try:
            return float(ex.amount_to_precision(symbol, amount))
        except Exception:
            pass
    return float(amount)


def open_market_with_ratio(
    ex: Any,
    symbol: str,
    side: str,
    total_usdt: float,
    market_ratio: float,
    leverage: int,
) -> tuple[float, float, str, OrderResult]:
    """Open position using a market order for market_ratio * total_usdt notional.

    Returns:
      entry_price (approx from order fill or last)
      filled_notional
      side_norm ('long'|'short')
      market_order_result
    """

    side_norm = (side or "").lower()
    if side_norm not in {"long", "short"}:
        raise ValueError("side must be Long or Short")

    # Binance futures: market buy=Long, sell=Short
    ccxt_side = "buy" if side_norm == "long" else "sell"

    notional = float(total_usdt) * float(market_ratio)

    # ccxt futures market order often needs amount (contracts/qty), not notional.
    # amount = notional / price
    ticker = ex.fetch_ticker(symbol)
    last = float(ticker["last"])

    amount = notional / last

    amount = _round_amount(ex, symbol, amount)
    if amount <= 0:
        raise ValueError("amount computed <= 0")

    # set leverage (best-effort)
    from exchange import set_leverage_and_margin, fetch_last_price

    set_leverage_and_margin(ex, symbol, leverage=leverage, margin_mode="cross")

    params: dict[str, Any] = {}
    order = ex.create_order(symbol=symbol, type="market", side=ccxt_side, amount=amount, params=params)

    order_ids = [order.get("id")]
    raw = [order]

    # try fetch fill price
    time.sleep(0.2)
    filled_price = None
    try:
        trades = ex.fetch_my_trades(symbol=symbol)
        # best-effort: pick latest trade
        if trades:
            filled_price = float(trades[-1]["price"])
    except Exception:
        filled_price = None

    entry_price = float(filled_price) if filled_price else fetch_last_price(ex, symbol)

    # filled_notional not directly available reliably; approximate with entry_price*amount
    filled_notional = float(entry_price) * float(amount)

    return entry_price, filled_notional, side_norm, OrderResult(order_ids=order_ids, raw=raw)


def place_grid_orders(
    ex: Any,
    symbol: str,
    side: str,
    entry_price: float,
    grid_prices: list[float],
    total_usdt: float,
    grid_ratio: float,
    leverage: int,
) -> OrderResult:
    """Place limit orders for each grid price using remaining notional.

    For simplicity: distribute grid_ratio * total_usdt equally across grid levels.
    """

    side_norm = (side or "").lower()
    if side_norm not in {"long", "short"}:
        raise ValueError("side must be Long or Short")

    ccxt_side = "buy" if side_norm == "long" else "sell"

    grid_notional = float(total_usdt) * float(grid_ratio)
    if len(grid_prices) == 0:
        return OrderResult(order_ids=[], raw=[])

    per_level_notional = grid_notional / len(grid_prices)

    from exchange import set_leverage_and_margin

    set_leverage_and_margin(ex, symbol, leverage=leverage, margin_mode="cross")

    order_ids: list[str] = []
    raw: list[dict[str, Any]] = []

    # Use clientOrderId to allow tracking/cancel
    # Note: Binance futures supports clientOrderId.
    base_tag = f"oneclick-at-" + str(int(time.time() * 1000))

    for i, p in enumerate(grid_prices):
        price = _round_price(ex, symbol, float(p))

        amount = per_level_notional / price
        amount = _round_amount(ex, symbol, amount)
        if amount <= 0:
            continue

        client_order_id = f"{base_tag}-L{i+1}"

        params: dict[str, Any] = {"clientOrderId": client_order_id}

        order = ex.create_order(
            symbol=symbol,
            type="limit",
            side=ccxt_side,
            price=price,
            amount=amount,
            params=params,
        )
        order_ids.append(order.get("id"))
        raw.append(order)

        # tiny throttle
        time.sleep(0.05)

    return OrderResult(order_ids=order_ids, raw=raw)


def cancel_all_open_orders(ex: Any, symbol: str) -> OrderResult:
    """Cancel all open orders for symbol."""
    res = OrderResult(order_ids=[], raw=[])
    try:
        open_orders = ex.fetch_open_orders(symbol)
    except Exception:
        open_orders = []

    for o in open_orders:
        oid = o.get("id")
        try:
            ex.cancel_order(oid, symbol)
            res.order_ids.append(oid)
            res.raw.append(o)
            time.sleep(0.05)
        except Exception as e:
            # keep going
            res.raw.append({"order": o, "error": str(e)})

    return res


def close_position_market(ex: Any, symbol: str, side: str) -> OrderResult:
    """Market close current position.

    Strategy: place opposite market order for position size.
    Requires fetch_balance/fetch_positions depending on exchange.
    For simplicity and compatibility, this function uses fetch_positions if available.
    """

    side_norm = (side or "").lower()
    if side_norm not in {"long", "short"}:
        raise ValueError("side must be Long or Short")

    # Need current position size
    pos_qty = None
    # Binance futures: ex.fetch_positions() exists.
    if hasattr(ex, "fetch_positions"):
        positions = ex.fetch_positions([symbol])
        # positions is list of dict
        for p in positions:
            if p.get("symbol") == symbol:
                # in binance futures, 'contracts' or 'positionAmt'
                qty = p.get("contracts")
                if qty is None:
                    qty = p.get("positionAmt")
                if qty is None:
                    # sometimes uses 'notional'
                    qty = p.get("size")
                pos_qty = qty
                break

    if pos_qty is None:
        # fallback: try balance? (won't be reliable)
        raise RuntimeError("Cannot fetch current position size; fetch_positions not available or returned empty")

    pos_qty = float(pos_qty)
    if abs(pos_qty) < 1e-12:
        return OrderResult(order_ids=[], raw=[])

    # if user asked to close long: sell pos_qty; close short: buy abs(pos_qty)
    # Position sign differs by exchange; we'll just use absolute qty and opposite side.
    ccxt_side = "sell" if side_norm == "long" else "buy"

    amount = abs(pos_qty)
    amount = _round_amount(ex, symbol, amount)

    params: dict[str, Any] = {}
    order = ex.create_order(symbol=symbol, type="market", side=ccxt_side, amount=amount, params=params)

    return OrderResult(order_ids=[order.get("id")], raw=[order])

