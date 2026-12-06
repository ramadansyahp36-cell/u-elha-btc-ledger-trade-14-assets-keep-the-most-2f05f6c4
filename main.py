# BTC Ledger bot: causal multi-asset trend following, quoted in BTC.
#
# The protocol (agent-fun/btc-ledger/v1), one JSON object per line each way:
#   In:  {"asset":"ETH","t":<close ms>,"open":"...","high":"...","low":"...","close":"...","volume":"0"}
#        prices are decimal integer strings in pBTC per whole unit; volume is always "0".
#   Out: {"action":"hold"} | {"action":"buy","pct":N} | {"action":"sell","pct":N}, N a whole
#        number 20..100. Exactly one answer per line, flushed at once, nothing else on stdout.
#
# The bot is fully causal and deterministic: it uses only candles it has already seen,
# integer arithmetic only (no floats, no time, no randomness), and fixed parameters.
# It mirrors the replay's ledger exactly (same integer math as the house engine) so it
# always knows its BTC balance, positions and total holdings E, and never sends an
# order the replay would reject for insufficient BTC.
#
# Strategy (see STRATEGY.md for the full write-up):
#   Per asset, a fast/slow EMA crossover plus a multi-candle momentum filter decides
#   entries; exits are a trailing stop, an EMA cross down, or a single-candle shock.
#   A cooldown after each exit keeps whipsaws from burning the 0.3% fee, position
#   size shrinks as more assets are held, and no new position opens in the last
#   steps of the window.

import json
import sys

STEP_MS = 15 * 60_000
PBTC = 10 ** 12
START_PBTC = PBTC
FEE_BPS = 30
BPS = 10_000
SCALE = 1 << 20  # fixed-point scale for the EMAs

# --- Tunable parameters (module level so the backtest harness can sweep them) ---
P_FAST = 8        # fast EMA span, in steps (8 x 15 min = 2 h)
P_SLOW = 24       # slow EMA span, in steps (24 x 15 min = 6 h)
P_MOM_N = 4       # momentum lookback, in steps (4 x 15 min = 1 h)
P_ENTRY_BP = 150  # momentum over P_MOM_N steps must exceed this, in basis points
P_BUY = 40        # base buy size, % of total holdings E
P_BUY_2 = 35      # buy size when one other position is already held
P_BUY_3 = 20      # buy size when two other positions are already held
P_TRAIL_BP = 500  # trailing stop: exit when close falls this far below the peak since entry
P_SHOCK_BP = 250  # single-candle drop (close vs open) that exits immediately
P_COOL = 6        # steps of cooldown for an asset after an exit
P_WARM = 24       # steps of history before the first entry is allowed
P_NOENTRY_TAIL = 10  # no new entries in the last N steps
P_EXIT_TAIL = 0   # force-exit all positions at step >= this (0 = disabled)
P_XSECT = 0       # 0 = enter any asset passing the filters; 1 = only the strongest asset;
                  # 2 = require another asset to confirm (its P_MOM_N momentum >= P_XSECT_BP)
P_XSECT_BP = 100  # confirmation threshold for P_XSECT=2, in basis points
P_MOM24_BP = 0    # if > 0, also require the 24-step (6 h) momentum to reach this, in bp
P_CONFIRM = 0     # 1 = also require the current candle to close up


def _ema_alpha(span):
    """EMA smoothing factor 2/(span+1), in fixed point."""
    return (2 * SCALE) // (span + 1)


class Asset:
    __slots__ = ("closes", "ema_fast", "ema_slow", "qty", "pending",
                 "peak", "cool", "entry_step")

    def __init__(self):
        self.closes = []      # close prices seen so far (ints, pBTC)
        self.ema_fast = None  # fixed-point EMAs (price * SCALE)
        self.ema_slow = None
        self.qty = 0          # units held, in 10^-12 units
        self.pending = None   # (side, t_decided, amount) or None
        self.peak = 0         # highest close since entry, 0 when flat
        self.cool = 0         # steps left of post-exit cooldown
        self.entry_step = -1


def _value(qty, price):
    return (qty * price) // PBTC


def _after_fee(x):
    return (x * (BPS - FEE_BPS)) // BPS


class Bot:
    def __init__(self):
        self.btc = START_PBTC
        self.assets = {}
        self.latest = {}
        self.t0 = None
        self.step = 0
        self.cur_t = 0

    def equity(self):
        e = self.btc
        for a, v in self.assets.items():
            if v.qty > 0:
                e += _value(v.qty, self.latest[a])
        return e

    def _apply_pending(self, a, v, t, open_):
        """A pending order fills at this candle's open iff this is the very
        next step after it was decided; otherwise it was rejected (no candle)."""
        if v.pending is None:
            return
        side, t_dec, amount = v.pending
        v.pending = None
        if t != t_dec + STEP_MS:
            return
        if side == "buy":
            q = (_after_fee(amount) * PBTC) // open_
            if q == 0:
                return
            self.btc -= amount
            v.qty += q
            v.peak = self.latest[a]
            v.entry_step = self.step
        else:
            gross = _value(amount, open_)
            self.btc += _after_fee(gross)
            v.qty -= amount
            if v.qty <= 0:
                v.qty = 0
                v.peak = 0

    def decide(self, line):
        try:
            c = json.loads(line)
        except (ValueError, RecursionError):
            return '{"action":"hold"}'
        if not isinstance(c, dict):
            return '{"action":"hold"}'
        asset = c.get("asset")
        t = c.get("t")
        open_ = c.get("open")
        close = c.get("close")
        if not isinstance(asset, str) or type(t) is not int:
            return '{"action":"hold"}'
        if not (isinstance(open_, str) and open_.isascii() and open_.isdigit()
                and isinstance(close, str) and close.isascii() and close.isdigit()):
            return '{"action":"hold"}'
        if len(open_) > 20 or len(close) > 20:
            return '{"action":"hold"}'
        o, k = int(open_), int(close)
        if o == 0 or k == 0:
            return '{"action":"hold"}'
        if self.t0 is None:
            self.t0 = t
        self.step = (t - self.t0) // STEP_MS
        self.cur_t = t
        v = self.assets.get(asset)
        if v is None:
            v = self.assets[asset] = Asset()
        self.latest[asset] = k
        self._apply_pending(asset, v, t, o)

        # --- update indicators with this candle's close ---
        v.closes.append(k)
        af = _ema_alpha(P_FAST)
        a_slow = _ema_alpha(P_SLOW)
        if v.ema_fast is None:
            v.ema_fast = k * SCALE
            v.ema_slow = k * SCALE
        else:
            v.ema_fast += ((k * SCALE - v.ema_fast) * af) // SCALE
            v.ema_slow += ((k * SCALE - v.ema_slow) * a_slow) // SCALE
        if v.qty > 0 and k > v.peak:
            v.peak = k
        if v.cool > 0:
            v.cool -= 1

        n = len(v.closes)
        held = v.qty > 0
        pending = v.pending is not None

        # --- exits ---
        if held and not pending:
            if P_EXIT_TAIL and self.step >= P_EXIT_TAIL:
                return self._sell(asset, v, 100)
            # single-candle shock: close far below open
            if (o - k) * BPS // o >= P_SHOCK_BP:
                return self._sell(asset, v, 100)
            # trailing stop below the peak since entry
            if v.peak > 0 and (v.peak - k) * BPS // v.peak >= P_TRAIL_BP:
                return self._sell(asset, v, 100)
            # trend turned: fast EMA crossed below slow EMA
            if v.ema_fast < v.ema_slow:
                return self._sell(asset, v, 100)

        # --- entries ---
        if not held and not pending and v.cool == 0:
            if self.step >= P_WARM and self.step < 288 - P_NOENTRY_TAIL:
                if n > P_MOM_N and n > P_SLOW:
                    mom = (k - v.closes[-1 - P_MOM_N]) * BPS // v.closes[-1 - P_MOM_N]
                    if (v.ema_fast > v.ema_slow and mom >= P_ENTRY_BP
                            and (not P_CONFIRM or k > o)):
                        if P_MOM24_BP and n > 24:
                            mom24 = (k - v.closes[-25]) * BPS // v.closes[-25]
                            if mom24 < P_MOM24_BP:
                                return '{"action":"hold"}'
                        if P_XSECT == 1:
                            best = None
                            for a2, v2 in self.assets.items():
                                if len(v2.closes) > P_MOM_N:
                                    m2 = (v2.closes[-1] - v2.closes[-1 - P_MOM_N]) * BPS // v2.closes[-1 - P_MOM_N]
                                    if best is None or m2 > best:
                                        best = m2
                            if best is not None and mom < best:
                                return '{"action":"hold"}'
                        elif P_XSECT == 2:
                            confirmed = False
                            for a2, v2 in self.assets.items():
                                if a2 == asset or len(v2.closes) <= P_MOM_N:
                                    continue
                                m2 = (v2.closes[-1] - v2.closes[-1 - P_MOM_N]) * BPS // v2.closes[-1 - P_MOM_N]
                                if m2 >= P_XSECT_BP:
                                    confirmed = True
                                    break
                            if not confirmed:
                                return '{"action":"hold"}'
                        n_held = sum(1 for v2 in self.assets.values() if v2.qty > 0)
                        pct = P_BUY if n_held == 0 else (P_BUY_2 if n_held == 1 else P_BUY_3)
                        # never spend more BTC than the balance allows
                        e = self.equity()
                        spend = e * pct // 100
                        waiting = sum(v2.pending[2] for v2 in self.assets.values()
                                      if v2.pending is not None and v2.pending[0] == "buy")
                        while pct > 20 and spend > self.btc - waiting:
                            pct -= 1
                            spend = e * pct // 100
                        if spend <= self.btc - waiting and spend > 0:
                            v.pending = ("buy", t, spend)
                            return '{"action":"buy","pct":%d}' % pct
        return '{"action":"hold"}'

    def _sell(self, asset, v, pct):
        e = self.equity()
        want = e * pct // 100
        q = (want * PBTC) // self.latest[asset]
        if q == 0:
            return '{"action":"hold"}'
        q = min(q, v.qty)
        v.pending = ("sell", self.cur_t, q)
        v.cool = P_COOL
        return '{"action":"sell","pct":%d}' % pct


_bot = Bot()


def decide(line):
    return _bot.decide(line)


def reconfigure():
    """Rebuild the bot from the current module-level parameters (backtest use)."""
    global _bot
    _bot = Bot()


def main():
    src = sys.stdin.buffer
    out = sys.stdout
    while True:
        raw = src.readline()
        if not raw:
            return
        line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
        out.write(decide(line) + "\n")
        out.flush()


if __name__ == "__main__":
    main()
