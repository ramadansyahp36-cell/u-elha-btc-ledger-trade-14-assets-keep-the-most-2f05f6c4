# STRATEGY.md — BTC Ledger bot

## The game in one paragraph

The bot starts with 1 BTC of paper money and trades ETH, SOL and RAY against
BTC on 15-minute candles, paying a 0.3% fee per trade and at least 20% of
total holdings per trade. Every trade fills at the *next* candle's open, so a
decision only pays if the move it bets on survives one more candle. The score
is `final BTC × (1 − worst drawdown)`: a 1% drawdown costs about 1% of score,
so cutting drawdown matters as much as growing the final balance. The final
window (2026-12-11 → 2026-12-14) is recorded after entries close, so nothing
here may depend on the practice window's particular shape — every rule below
is causal (past candles only) and was chosen on a broad plateau, not a sharp
peak (see "Validation").

## How the bot decides

One independent trend state per asset, all in exact integer arithmetic
(fixed-point EMAs, basis-point momentum ratios — no floats, no clock, no
randomness, so two runs always answer identically).

**State the bot mirrors.** The bot replicates the replay's ledger exactly
(same integer math as the house engine): BTC balance, quantity held per asset,
latest close per asset, and any order still waiting to fill. A pending buy
fills at the next candle's open only when that candle is the very next step;
otherwise it was rejected and the bot drops it. From this mirror it always
knows total holdings `E` and never sends a buy the replay would reject for
insufficient BTC.

**Entry** (asset not held, no order pending, cooldown expired, at least 24
steps of history, and not in the last 10 steps of the window):

- fast EMA (span 8 steps = 2 h) above slow EMA (span 24 steps = 6 h), **and**
- 4-step (1 h) momentum above +150 bp.

Both filters must agree: the EMA crossover says the medium-term trend is up,
the momentum says the move is happening *now*, not three hours ago. The
150 bp bar is high on purpose — 15-minute noise is ~30–45 bp per candle, so a
weaker bar fires on chop and each false entry costs the 0.3% fee twice.

**Position size.** First position 40% of `E`, second 35%, third 20%, and the
bot trims a buy down (never below 20%) if the BTC balance cannot cover it
together with buys still waiting to fill. In practice the three buys land
near 40/35/24, i.e. the bot is ~99% invested once a market-wide move is
confirmed. Sizing is a share of `E`, not of cash, so a position bought after
the portfolio has already risen is proportionally larger.

**Exit** (asset held, no order pending) — sell 100% of the position on the
first of:

- *Trailing stop:* close 5.00% below the highest close since entry.
- *Shock exit:* the current candle closes 2.50% below its own open.
- *Trend exit:* fast EMA crosses back below slow EMA.
- No forced exit near the end: the window's last candles are usually still
  trending, and the closing sale happens at the last close anyway.

The trailing stop is deliberately wide (5%): the practice rally's mid-move
pullbacks were ~2%, and a tighter stop (tested at 1.5–3%) sold the pullback
and re-bought higher. The shock exit covers the case the trailing stop is
too slow for — a sudden vertical drop inside one candle.

**Cooldown.** After any exit the asset waits 6 steps before it may re-enter,
so a whipsaw cannot churn the fee repeatedly.

**What the bot does not do.** No shorting (the protocol has none), no new
entries in the last 10 steps (an order there would fill at most a few candles
before the forced closing sale, so its upside is capped and its fee is not),
no cross-asset confirmation requirement (tested: it delayed the strongest
asset's entry and scored worse), no 6-hour momentum filter (same reason), and
no hard-coded dates or price levels from the practice window.

## Parameters (all in `main.py`, module level)

| Parameter | Value | Meaning |
|---|---|---|
| `P_FAST` / `P_SLOW` | 8 / 24 steps | EMA spans (2 h / 6 h) |
| `P_MOM_N` / `P_ENTRY_BP` | 4 steps / 150 bp | 1 h momentum must beat +1.50% |
| `P_BUY` / `P_BUY_2` / `P_BUY_3` | 40 / 35 / 20 % | buy size by number of positions held |
| `P_TRAIL_BP` | 500 bp | trailing stop below peak since entry |
| `P_SHOCK_BP` | 250 bp | single-candle drop that exits at once |
| `P_COOL` | 6 steps | cooldown after an exit |
| `P_WARM` | 24 steps | history required before first entry |
| `P_NOENTRY_TAIL` | 10 steps | no new entries in the last 10 steps |

## Practice-window result (kit grade-local, `--driver process`)

- **Score 1.052659 BTC** (final 1.073170 BTC, worst drawdown 1.91%, 7 trades)
- The window was flat for ~240 steps, then all three assets rallied +8–11%
  in the last 12 hours. The bot sat out the chop (two small RAY whipsaws
  cost ~0.6%), entered RAY at step 228 and ETH/SOL at step 231 at ~99%
  exposure, and rode the rally to the end.
- For scale on this window: hold = 1.0000, practice #50 = 1.1575 (hindsight
  DP schedules the causal bot cannot reproduce), #100 = 1.1119, #200 = 1.0805,
  #500 = 1.0649, #1000 = 1.0544. This entry sits just below #1000 on practice;
  its edge is robustness on an unseen window, not practice rank.

## Validation

- `tools/backtest.py` is an exact integer port of the house engine
  (`sim/btc-ledger/ledger.ts` in the kit): BTC quoting, next-open fills,
  0.3% fee, equity curve, drawdown, score. It reproduces the kit's own
  baselines exactly — hold scores 1.000000000000 with 0 trades, and the
  momentum baseline scores 0.620892 / final 0.787967 / drawdown 212032 ppm /
  440 trades, identical to `grade-local` on the same bot.
- Parameter sweeps (four rounds, ~1,500 combinations) show a broad plateau:
  entry 150 bp with fast 8 / slow 24 / momentum 4 scores 1.0527, and the
  neighbouring settings (entry 120–200 bp, fast 6–8, slow 24–32, momentum
  4–8, trail 400–600 bp, cooldown 6–12) all land within 1.033–1.053. The
  chosen point is the middle of that plateau, not its edge.
- Walk-forward (same parameters, no re-tuning): first half (flat chop)
  0.9867 with 3 trades; second half (rally) 1.0573 with 3 trades. The
  strategy loses ~1.3% in chop and captures the rally — the expected profile
  of a trend follower, with no parameter that only works on one half.
- Determinism: the full 864-line practice window run twice gives
  byte-identical answers, in 0.04 s, with empty stderr.
