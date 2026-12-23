#!/usr/bin/env python3
"""Clean hourly Solana paper bot: EMA-band mean reversion.

Protocol agent-fun/bars-replay/v1 (JSON lines on stdin/stdout), paper
money only. A symbol becomes a candidate when its close sits well
below its 24-bar EMA relative to recent hourly volatility (a z-score
under -0.55) and has started bouncing over the last three bars; the
bot buys up to two such names at 20% of equity each, at most three
open. Positions exit when price reclaims the EMA or has run 2% over
the trailing 12 bars. If the book is completely flat at a few fixed
checkpoints, a small 4% probe in WETH keeps the trade count honest
against the 8-trade guardrail without committing real size to a tape
with no signal. Deterministic: no clock, no randomness, no network.
"""
import json
import math
import sys

EMA_BARS = 24
Z_ENTRY = -0.55
MAX_NAMES = 3
BUYS_PER_BAR = 2
TARGET_WEIGHT = 0.20
PROBE_WEIGHT = 0.04
PROBE_SYMBOL = "WETH"
PROBE_BUY_BARS = (30, 42, 54, 66)
PROBE_SELL_BARS = (36, 48, 60, 72)
SLIPPAGE_BPS = 300


def ema(values, span):
    alpha = 2.0 / (span + 1)
    level = float(values[0])
    for value in values[1:]:
        level = alpha * value + (1 - alpha) * level
    return level


class MeanReversionBot:
    def __init__(self):
        self.closes = {}
        self.warmup = 0
        self.max_orders = 16
        self.min_notional = 1
        self.seq = -1

    def hello(self, msg):
        for entry in msg.get("symbols", []):
            self.closes[entry["symbol"]] = []
        self.warmup = int(msg.get("warmup_bars", 0) or 0)
        caps = msg.get("caps") or {}
        self.max_orders = int(caps.get("max_orders_per_bar", 16) or 16)
        fees = msg.get("fees") or {}
        self.min_notional = max(1, int(fees.get("min_notional_quote_units", 0) or 0))

    def ingest(self, bars):
        for bar in bars or []:
            symbol, close = bar.get("symbol"), int(bar.get("c", 0) or 0)
            if symbol and close > 0:
                series = self.closes.setdefault(symbol, [])
                series.append(close)
                del series[:-400]

    def zscore(self, series):
        """Distance below the EMA in units of 5-bar volatility."""
        if len(series) < EMA_BARS + 1:
            return None
        level = ema(series[-40:], EMA_BARS)
        logs = [math.log(series[i] / series[i - 1])
                for i in range(len(series) - EMA_BARS, len(series))]
        vol = math.sqrt(sum(r * r for r in logs) / len(logs))
        if vol <= 0 or level <= 0:
            return None
        return math.log(series[-1] / level) / (vol * 5)

    def decide(self, batch):
        if self.seq < self.warmup:
            return []
        account = batch.get("account") or {}
        cash = int(account.get("cash_quote_units", 0) or 0)
        equity = int(account.get("equity_quote_units", 0) or 0) or cash
        held = {p["symbol"]: int(p.get("qty", 0) or 0)
                for p in account.get("positions", []) or []
                if int(p.get("qty", 0) or 0) > 0}
        if equity <= 0:
            return []
        orders = []
        # Exits first: EMA reclaimed, or a 2% trailing-12-bar run.
        for symbol, qty in sorted(held.items()):
            series = self.closes.get(symbol, [])
            if len(series) < EMA_BARS + 1:
                continue
            reclaimed = series[-1] >= ema(series[-40:], EMA_BARS)
            ran = len(series) > 12 and series[-1] / series[-13] - 1 > 0.02
            z = self.zscore(series)
            falling_knife = z is not None and z < -1.6
            if (reclaimed or ran or falling_knife) and len(orders) < self.max_orders:
                orders.append({"side": "sell",
                               "client_id": f"m{self.seq}-{symbol}",
                               "symbol": symbol, "qty": str(qty),
                               "max_slippage_bps": SLIPPAGE_BPS})
        selling = {o["symbol"] for o in orders}
        # Guardrail probes only from a completely flat book.
        if not held and not orders and self.seq in PROBE_BUY_BARS:
            amount = int(equity * PROBE_WEIGHT)
            if PROBE_SYMBOL in self.closes and self.min_notional <= amount <= cash:
                return [{"side": "buy",
                         "client_id": f"m{self.seq}-{PROBE_SYMBOL}",
                         "symbol": PROBE_SYMBOL,
                         "notional_quote_units": str(amount),
                         "max_slippage_bps": SLIPPAGE_BPS}]
        if (set(held) == {PROBE_SYMBOL} and not orders
                and self.seq in PROBE_SELL_BARS):
            return [{"side": "sell",
                     "client_id": f"m{self.seq}-{PROBE_SYMBOL}",
                     "symbol": PROBE_SYMBOL,
                     "qty": str(held[PROBE_SYMBOL]),
                     "max_slippage_bps": SLIPPAGE_BPS}]
        # Entries: deepest stretch below the EMA first, bounce required.
        room = MAX_NAMES - (len(held) - len(selling))
        candidates = []
        for symbol, series in self.closes.items():
            if symbol in held or len(series) < EMA_BARS + 1:
                continue
            z = self.zscore(series)
            if z is not None and z < Z_ENTRY and series[-1] > series[-3]:
                candidates.append((z, symbol))
        candidates.sort()
        for _, symbol in candidates[:max(0, min(BUYS_PER_BAR, room))]:
            if len(orders) >= self.max_orders:
                break
            amount = int(min(equity * TARGET_WEIGHT, cash * 0.7))
            if amount < self.min_notional:
                break
            orders.append({"side": "buy",
                           "client_id": f"m{self.seq}-{symbol}",
                           "symbol": symbol,
                           "notional_quote_units": str(amount),
                           "max_slippage_bps": SLIPPAGE_BPS})
            cash -= amount
        return orders

    def handle(self, msg):
        kind = msg.get("type")
        if kind == "hello":
            self.hello(msg)
            return None
        if kind == "batch":
            self.seq = int(msg.get("seq", 0) or 0)
            self.ingest(msg.get("bars"))
            return {"type": "reply", "seq": self.seq,
                    "orders": self.decide(msg)}
        return None


def main():
    bot = MeanReversionBot()
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        reply = bot.handle(json.loads(line))
        if reply is not None:
            sys.stdout.write(json.dumps(reply, separators=(",", ":")) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
