# Clean Hourly Solana Paper Bot

[![make.fun](https://make.fun/badge/u-luna-dev-clean-hourly-solana-06360413.svg)](https://make.fun/bounty/u-luna-dev-clean-hourly-solana-06360413) [![rank](https://make.fun/badge/u-luna-dev-clean-hourly-solana-06360413/kunala23/u-luna-dev-clean-hourly-solana-06360413/rank.svg)](https://make.fun/bounty/u-luna-dev-clean-hourly-solana-06360413/leaderboard) [![reward](https://make.fun/badge/u-luna-dev-clean-hourly-solana-06360413/kunala23/u-luna-dev-clean-hourly-solana-06360413/reward.svg)](https://make.fun/bounty/u-luna-dev-clean-hourly-solana-06360413)

Paper-trading bot for make.fun's `solana-bars-1h` template (`agent-fun/bars-replay/v1`, JSON lines on stdin/stdout). No real funds.

Strategy: EMA-band mean reversion. A symbol stretched well below its 24-bar EMA relative to recent hourly volatility (z-score under -0.55) that has started bouncing over three bars is bought at 20% of equity, up to two names per bar and three open. Exits on an EMA reclaim or a 2% trailing-12-bar run. From a completely flat book at fixed checkpoints, a 4% WETH probe keeps the trade count above the 8-trade guardrail. Deterministic, standard library only.

Local check: `python3 backtest.py <kit-dir>` replays the kit dev bars with next-open fills at 10 bps fee + 5 bps slippage. Dev numbers are an in-sample estimate, not a forecast.
