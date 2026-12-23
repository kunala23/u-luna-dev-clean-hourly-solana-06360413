#!/usr/bin/env python3
"""Replay the kit dev bars through MeanReversionBot, next-open fills.

Usage: python3 backtest.py <kit-dir>   (kit-dir contains dataset/bars)
Approximates the harness: orders fill at the next bar's open with
10 bps fee + 5 bps slippage, positions flatten at the final close.
A local estimate only -- the forward window can behave differently.
"""
import glob
import gzip
import json
import os
import sys

from main import MeanReversionBot

CAPITAL = 10_000_000_000  # micro-USDC
COST = 0.0015


def load(kit):
    data = {}
    for path in sorted(glob.glob(os.path.join(kit, "dataset", "bars", "*.ndjson.gz"))):
        symbol = os.path.basename(path).split(".")[0]
        with gzip.open(path, "rt") as fh:
            data[symbol] = [json.loads(line) for line in fh]
    return data


def run(kit):
    data = load(kit)
    symbols = sorted(data)
    bars = min(len(v) for v in data.values())
    bot = MeanReversionBot()
    bot.hello({"symbols": [{"symbol": s} for s in symbols],
               "caps": {"max_orders_per_bar": 16},
               "fees": {"min_notional_quote_units": "1000000"}})
    cash, positions, pending, trades = float(CAPITAL), {}, [], 0
    peak, max_dd = cash, 0.0
    for i in range(bars):
        for order in pending:
            symbol = order["symbol"]
            price = int(data[symbol][i]["o"])
            if order["side"] == "buy":
                amount = int(order["notional_quote_units"])
                if amount <= cash:
                    positions[symbol] = positions.get(symbol, 0.0) + amount * (1 - COST) / price
                    cash -= amount
                    trades += 1
            elif symbol in positions:
                cash += positions.pop(symbol) * price * (1 - COST)
                trades += 1
        equity = cash + sum(q * int(data[s][i]["c"]) for s, q in positions.items())
        peak = max(peak, equity)
        max_dd = max(max_dd, 1 - equity / peak)
        batch = {"type": "batch", "seq": i,
                 "bars": [{"symbol": s, "c": data[s][i]["c"]} for s in symbols],
                 "account": {"cash_quote_units": str(int(cash)),
                             "equity_quote_units": str(int(equity)),
                             "positions": [{"symbol": s, "qty": str(int(q * 1e9))}
                                           for s, q in positions.items()]}}
        pending = bot.handle(batch)["orders"] if i < bars - 1 else []
    final = cash + sum(q * int(data[s][-1]["c"]) * (1 - COST)
                       for s, q in positions.items())
    print(f"bars={bars} trades={trades} net_pnl_usdc={(final - CAPITAL) / 1e6:.2f} "
          f"max_drawdown={max_dd * 100:.2f}%")


if __name__ == "__main__":
    run(sys.argv[1])
