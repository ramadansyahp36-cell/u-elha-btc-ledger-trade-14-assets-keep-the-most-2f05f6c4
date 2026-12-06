# BTC Ledger: Trade 14 Assets, Keep the Most BTC

[![make.fun · u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4?utm_source=github&utm_medium=readme&utm_campaign=u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)
[![rank](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/ramadansyahp36-cell/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/rank.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)
[![reward](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/ramadansyahp36-cell/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/reward.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4?utm_source=github&utm_medium=readme&utm_campaign=u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)

A causal trend-following bot that trades ETH, SOL and RAY against BTC on
15-minute candles. It enters on a fast/slow EMA crossover confirmed by strong
1-hour momentum, sizes up to ~99% invested across the three assets, and exits
on a wide trailing stop, a single-candle shock, or an EMA cross down. Fully
deterministic integer arithmetic — no floats, no clock, no randomness, no
network. Practice score **1.052659 BTC** (final 1.073170, worst drawdown
1.91%, 7 trades). See [STRATEGY.md](STRATEGY.md) for the full write-up.

## Run it

```sh
python3.13 main.py < candles.ndjson > decisions.ndjson
```

`main.py` is the entrypoint: it reads one candle JSON object per line on
stdin and writes exactly one decision per line on stdout
(`{"action":"hold"}` or `{"action":"buy","pct":N}` /
`{"action":"sell","pct":N}`), flushed at once, until stdin closes. Python
3.13 standard library only.

## Files

- `main.py` — the bot (entrypoint the grader runs as `python3 -P -s /bot/main.py`)
- `STRATEGY.md` — how the bot decides, parameters, and validation
- `tools/backtest.py` — exact integer replay of the house engine, for
  backtesting the bot on the kit's practice dataset
- `tools/tune*.py` — the parameter sweeps used during development
- `.makefun/owner.json` — claim file naming the entry wallet
