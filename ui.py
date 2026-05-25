from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Any

import pandas as pd
from PyQt5 import QtCore, QtWidgets

from atr_grid import build_atr_grid_prices, compute_atr
from exchange import create_exchange, fetch_ohlcv_df
from trader import (
    cancel_all_open_orders,
    close_position_market,
    open_market_with_ratio,
    place_grid_orders,
)


class WorkerSignals(QtCore.QObject):
    log = QtCore.pyqtSignal(str)
    status = QtCore.pyqtSignal(str)
    done = QtCore.pyqtSignal(str)
    error = QtCore.pyqtSignal(str)


class OneClickWorker(QtCore.QRunnable):
    def __init__(self, ex: Any, params: dict[str, Any]):
        super().__init__()
        self.ex = ex
        self.params = params
        self.signals = WorkerSignals()

    def run(self):
        p = self.params
        try:
            self.signals.status.emit("计算ATR并生成网格...")
            self.signals.log.emit("---")

            symbol = p["symbol"]
            side = p["side"]
            total_usdt = float(p["total_usdt"])
            atr_period = int(p["atr_period"])
            grid_levels = int(p["grid_levels"])
            lower_mult = float(p["grid_lower_atr_mult"])
            upper_mult = float(p["grid_upper_atr_mult"])
            leverage = int(p["leverage"])
            tf_atr = p["timeframe_for_atr"]

            limit = max(200, atr_period * 5)
            raw = fetch_ohlcv_df(self.ex, symbol, tf_atr, limit=limit)
            df = pd.DataFrame(raw)
            atr_series = compute_atr(df, period=atr_period)
            atr = float(atr_series.iloc[-1])

            entry_price, filled_notional, side_norm, _ = open_market_with_ratio(
                self.ex,
                symbol=symbol,
                side=side,
                total_usdt=total_usdt,
                market_ratio=0.3,
                leverage=leverage,
            )

            self.signals.log.emit(f"ATR({tf_atr}, n={atr_period})={atr:.6f}")
            self.signals.log.emit(
                f"市价入场: entry≈{entry_price:.6f}, side={side_norm}, filled_notional≈{filled_notional:.2f}"
            )

            grid_prices = build_atr_grid_prices(
                entry_price=entry_price,
                atr=atr,
                side=side,
                grid_levels=grid_levels,
                lower_atr_mult=lower_mult,
                upper_atr_mult=upper_mult,
            )

            order_result = place_grid_orders(
                self.ex,
                symbol=symbol,
                side=side,
                entry_price=entry_price,
                grid_prices=grid_prices,
                total_usdt=total_usdt,
                grid_ratio=0.7,
                leverage=leverage,
            )

            self.signals.log.emit(f"网格限价层: {len(grid_prices)} 个")
            self.signals.log.emit("网格价格: " + ", ".join(f"{x:.6f}" for x in grid_prices))
            self.signals.log.emit(
                "网格下单 order_ids: " + ",".join([str(x) for x in order_result.order_ids])
            )

            self.signals.status.emit("下单完成")
            self.signals.log.emit("---")
            self.signals.done.emit("ok")
        except Exception as e:
            self.signals.status.emit("下单失败")
            self.signals.error.emit(str(e))


class FlattenWorker(QtCore.QRunnable):
    def __init__(self, ex: Any, symbol: str, side: str):
        super().__init__()
        self.ex = ex
        self.symbol = symbol
        self.side = side
        self.signals = WorkerSignals()

    def run(self):
        try:
            self.signals.status.emit("撤网并市价平仓...")
            self.signals.log.emit("---")

            cancel_res = cancel_all_open_orders(self.ex, self.symbol)
            self.signals.log.emit(f"撤单完成: {len(cancel_res.order_ids)} 个")

            close_res = close_position_market(self.ex, symbol=self.symbol, side=self.side)
            self.signals.log.emit("平仓完成: " + ",".join([str(x) for x in close_res.order_ids]))

            self.signals.status.emit("平仓完成")
            self.signals.log.emit("---")
            self.signals.done.emit("ok")
        except Exception as e:
            self.signals.status.emit("平仓失败")
            self.signals.error.emit(str(e))


_TF_OPTIONS = [("1min", "1m"), ("15min", "15m"), ("1h", "1h"), ("4h", "4h"), ("1d", "1d")]

_SYMBOL_OPTIONS = [
    "BTC/USDT", "ETH/USDT", "BNB/USDT", "SOL/USDT", "XRP/USDT",
    "DOGE/USDT", "ADA/USDT", "AVAX/USDT", "LINK/USDT", "DOT/USDT",
    "TRX/USDT", "MATIC/USDT", "LTC/USDT", "BCH/USDT", "ATOM/USDT",
    "UNI/USDT", "ETC/USDT", "FIL/USDT", "APT/USDT", "ARB/USDT",
]


class AppUI(QtWidgets.QWidget):
    def __init__(self, config: dict[str, Any]):
        super().__init__()
        self.config = config

        self.ex = create_exchange(
            config.get("exchange", "binance"),
            use_testnet=bool(config.get("use_testnet", False)),
        )

        self.pool = QtCore.QThreadPool.globalInstance()

        self.setWindowTitle("一键下单软件 - ATR动态网格")
        self.resize(980, 560)

        self._build_ui()
        self._load_default_values()

    def _build_ui(self):
        main = QtWidgets.QVBoxLayout(self)

        form = QtWidgets.QGridLayout()
        main.addLayout(form)

        self.symbol_combo = QtWidgets.QComboBox()
        self.symbol_combo.setEditable(True)
        self.symbol_combo.addItems(_SYMBOL_OPTIONS)

        self.total_edit = QtWidgets.QDoubleSpinBox()
        self.total_edit.setDecimals(6)
        self.total_edit.setMaximum(1e12)
        self.total_edit.setValue(100)

        self.atr_period_spin = QtWidgets.QSpinBox(); self.atr_period_spin.setRange(2, 500); self.atr_period_spin.setValue(14)
        self.grid_levels_spin = QtWidgets.QSpinBox(); self.grid_levels_spin.setRange(1, 1000); self.grid_levels_spin.setValue(10)
        self.lower_mult_spin = QtWidgets.QDoubleSpinBox(); self.lower_mult_spin.setDecimals(4); self.lower_mult_spin.setRange(0.0001, 1e6); self.lower_mult_spin.setValue(1.0)
        self.upper_mult_spin = QtWidgets.QDoubleSpinBox(); self.upper_mult_spin.setDecimals(4); self.upper_mult_spin.setRange(0.0001, 1e6); self.upper_mult_spin.setValue(1.0)
        self.leverage_spin = QtWidgets.QSpinBox(); self.leverage_spin.setRange(1, 200); self.leverage_spin.setValue(5)

        self.tf_atr_combo = QtWidgets.QComboBox()
        for label, _ in _TF_OPTIONS:
            self.tf_atr_combo.addItem(label)

        form.addWidget(QtWidgets.QLabel("Symbol"), 0, 0)
        form.addWidget(self.symbol_combo, 0, 1)

        form.addWidget(QtWidgets.QLabel("Total USDT(30%市价+70%网格)"), 1, 0)
        form.addWidget(self.total_edit, 1, 1)

        form.addWidget(QtWidgets.QLabel("ATR Period"), 2, 0)
        form.addWidget(self.atr_period_spin, 2, 1)
        form.addWidget(QtWidgets.QLabel("ATR TF"), 2, 2)
        form.addWidget(self.tf_atr_combo, 2, 3)

        form.addWidget(QtWidgets.QLabel("Grid levels"), 3, 0)
        form.addWidget(self.grid_levels_spin, 3, 1)
        form.addWidget(QtWidgets.QLabel("Lower ATR mult"), 3, 2)
        form.addWidget(self.lower_mult_spin, 3, 3)

        form.addWidget(QtWidgets.QLabel("Upper ATR mult"), 4, 2)
        form.addWidget(self.upper_mult_spin, 4, 3)
        form.addWidget(QtWidgets.QLabel("Leverage"), 4, 0)
        form.addWidget(self.leverage_spin, 4, 1)

        order_row = QtWidgets.QHBoxLayout()
        main.addLayout(order_row)

        self.long_btn = QtWidgets.QPushButton("做多下单\n(市价30% + ATR网格70%)")
        self.long_btn.setStyleSheet("background-color: #16a34a; color: white; font-weight: bold; padding: 8px;")
        self.short_btn = QtWidgets.QPushButton("做空下单\n(市价30% + ATR网格70%)")
        self.short_btn.setStyleSheet("background-color: #dc2626; color: white; font-weight: bold; padding: 8px;")
        order_row.addWidget(self.long_btn)
        order_row.addWidget(self.short_btn)

        flatten_row = QtWidgets.QHBoxLayout()
        main.addLayout(flatten_row)

        self.flatten_long_btn = QtWidgets.QPushButton("平多仓(撤网+市价平仓)")
        self.flatten_long_btn.setStyleSheet("background-color: #15803d; color: white; padding: 6px;")
        self.flatten_short_btn = QtWidgets.QPushButton("平空仓(撤网+市价平仓)")
        self.flatten_short_btn.setStyleSheet("background-color: #b91c1c; color: white; padding: 6px;")
        flatten_row.addWidget(self.flatten_long_btn)
        flatten_row.addWidget(self.flatten_short_btn)

        self.status_label = QtWidgets.QLabel("就绪")
        self.status_label.setStyleSheet("color: #0b5")
        main.addWidget(self.status_label)

        self.log = QtWidgets.QPlainTextEdit()
        self.log.setReadOnly(True)
        main.addWidget(self.log, 1)

        self.long_btn.clicked.connect(lambda: self.on_one_click("long"))
        self.short_btn.clicked.connect(lambda: self.on_one_click("short"))
        self.flatten_long_btn.clicked.connect(lambda: self.on_flatten("long"))
        self.flatten_short_btn.clicked.connect(lambda: self.on_flatten("short"))

    def _load_default_values(self):
        default_symbol = str(self.config.get("symbol", "BTC/USDT"))
        if default_symbol in _SYMBOL_OPTIONS:
            self.symbol_combo.setCurrentIndex(_SYMBOL_OPTIONS.index(default_symbol))
        else:
            self.symbol_combo.setCurrentText(default_symbol)
        self.total_edit.setValue(float(self.config.get("total_usdt", 100)))
        self.atr_period_spin.setValue(int(self.config.get("atr_period", 14)))
        self.grid_levels_spin.setValue(int(self.config.get("grid_levels", 10)))
        self.lower_mult_spin.setValue(float(self.config.get("grid_lower_atr_mult", 1.0)))
        self.upper_mult_spin.setValue(float(self.config.get("grid_upper_atr_mult", 1.0)))
        self.leverage_spin.setValue(int(self.config.get("leverage", 5)))
        default_tf = str(self.config.get("timeframe_for_atr", "1h"))
        tf_values = [v for _, v in _TF_OPTIONS]
        idx = tf_values.index(default_tf) if default_tf in tf_values else 2
        self.tf_atr_combo.setCurrentIndex(idx)

    def append_log(self, s: str):
        self.log.appendPlainText(s)

    def on_one_click(self, side: str):
        params = {
            "symbol": self.symbol_combo.currentText().strip(),
            "side": side,
            "total_usdt": float(self.total_edit.value()),
            "atr_period": int(self.atr_period_spin.value()),
            "grid_levels": int(self.grid_levels_spin.value()),
            "grid_lower_atr_mult": float(self.lower_mult_spin.value()),
            "grid_upper_atr_mult": float(self.upper_mult_spin.value()),
            "leverage": int(self.leverage_spin.value()),
            "timeframe_for_atr": _TF_OPTIONS[self.tf_atr_combo.currentIndex()][1],
        }

        worker = OneClickWorker(self.ex, params)
        worker.signals.log.connect(self.append_log)
        worker.signals.status.connect(self.status_label.setText)
        worker.signals.error.connect(self._on_error)
        self.pool.start(worker)

    def on_flatten(self, side: str):
        symbol = self.symbol_combo.currentText().strip()

        worker = FlattenWorker(self.ex, symbol=symbol, side=side)
        worker.signals.log.connect(self.append_log)
        worker.signals.status.connect(self.status_label.setText)
        worker.signals.error.connect(self._on_error)
        self.pool.start(worker)

    def _on_error(self, msg: str):
        self.status_label.setText("失败")
        QtWidgets.QMessageBox.critical(self, "Error", msg)


