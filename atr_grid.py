from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd


def compute_atr(df: pd.DataFrame, period: int = 14) -> pd.Series:
    """ATR using Wilder's smoothing (EMA with alpha=1/period)."""
    high = df["high"]
    low = df["low"]
    close = df["close"]

    prev_close = close.shift(1)

    tr = pd.concat(
        [
            (high - low).abs(),
            (high - prev_close).abs(),
            (low - prev_close).abs(),
        ],
        axis=1,
    ).max(axis=1)

    # Wilder's smoothing: ATR_t = (ATR_{t-1}*(n-1)+TR_t)/n
    # Equivalent to EMA with alpha=1/n and adjust=False.
    atr = tr.ewm(alpha=1 / period, adjust=False).mean()
    return atr


def build_atr_grid_prices(
    entry_price: float,
    atr: float,
    side: str,
    grid_levels: int,
    lower_atr_mult: float = 1.0,
    upper_atr_mult: float = 1.0,
) -> list[float]:
    """Build grid limit prices around entry using ATR multipliers.

    For Long: prices below entry (downside grid).
    For Short: prices above entry (upside grid).

    We create a uniform spacing from:
      - Long: entry - lower_atr_mult*atr  --> ... --> entry - step
      - Short: entry + entry_step ... --> entry + upper_atr_mult*atr

    Note: We exclude exactly entry_price to avoid immediate fill.
    """
    if grid_levels <= 0:
        return []

    side = (side or "").lower()
    if side not in {"long", "short"}:
        raise ValueError("side must be Long or Short")

    atr = float(atr)
    if atr <= 0:
        raise ValueError("atr must be > 0")

    if side == "long":
        start = entry_price - lower_atr_mult * atr
        end = entry_price
        # exclude end
        step = (end - start) / (grid_levels + 1)
        prices = [entry_price - (i + 1) * step for i in range(grid_levels)]
    else:
        start = entry_price
        end = entry_price + upper_atr_mult * atr
        step = (end - start) / (grid_levels + 1)
        prices = [entry_price + (i + 1) * step for i in range(grid_levels)]

    # ensure monotonic
    prices = [float(p) for p in prices]
    return prices


@dataclass
class GridPlan:
    entry_price: float
    atr: float
    grid_prices: list[float]


