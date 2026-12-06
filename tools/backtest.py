#!/usr/bin/env python3.13
"""Exact backtest replay for the BTC Ledger bounty (agent-fun/btc-ledger/v1).

Faithful Python port of the house engine in the kit (sim/btc-ledger/ledger.ts):
  - BTC-quoted candles: o = floor(o_a * 10^12 / o_btc), c = floor(c_a * 10^12 / c_btc)
    from the USD (USDC, usd_scale 12) candles in dataset/candles/.
  - Integer arithmetic only (Python ints == BigInt here), fee 30 bps, floor division.
  - Fills at the next candle's open, in decision order, before that step's lines.
  - Equity curve e_0 = 1 BTC, then holdings at each step's closes, then F.
  - Score = floor(F * e_w / peak_w) where w minimises e_t / peak_t.

Usage:
  python3 tools/backtest.py [--bot main] [--first N] [--last N] [--params k=v ...]
    --bot: which bot module to load (default: main.py at repo root)
    --first/--last: restrict the step window (walk-forward splits)
    --params: override STRATEGY params, e.g. fast=4 slow=16 buy_pct=30
  Prints score, final BTC, drawdown (ppm), trades, fills and per-asset stats.
  Exit code 0 always (a bad score is data, not a crash); crashes raise.
"""
import gzip
import json
import os
import sys

KIT = os.path.expanduser(
    "~/workspace/makefun/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4-kit")
DATA = os.path.join(KIT, "dataset", "candles")
PBTC = 10 ** 12
START = PBTC
FEE_BPS = 30
BPS = 10_000
STEP_MS = 15 * 60_000
UNIVERSE = ["ETH", "SOL", "RAY"]


def load_usd(asset):
    rows = []
    with gzip.open(os.path.join(DATA, asset + ".ndjson.gz"), "rt") as f:
        for line in f:
            d = json.loads(line)
            rows.append((d["t"], int(d["o"]), int(d["h"]), int(d["l"]), int(d["c"])))
    return rows


def quoted_steps(first=0, last=None):
    """Return list of steps; each step is a list of (asset, t, o, h, l, c) in
    universe order, BTC-quoted exactly like btcQuotedCandle."""
    btc = {t: (o, h, l, c) for (t, o, h, l, c) in load_usd("BTC")}
    series = {a: load_usd(a) for a in UNIVERSE}
    n = len(series["ETH"])
    steps = []
    for k in range(n):
        step = []
        for a in UNIVERSE:
            t, o, h, l, c = series[a][k]
            bo, bh, bl, bc = btc[t]
            qo = (o * PBTC) // bo
            qc = (c * PBTC) // bc
            qh = max(qo, qc, (h * PBTC) // bl)
            ql = min(qo, qc, (l * PBTC) // bh)
            step.append((a, t, qo, qh, ql, qc))
        steps.append(step)
    if last is None:
        last = len(steps)
    return steps[first:last]


def value(qty, price):
    return (qty * price) // PBTC


def after_fee(x):
    return (x * (BPS - FEE_BPS)) // BPS


class Engine:
    """Port of LedgerEngine.run / scoreOf."""

    def __init__(self, steps):
        self.steps = steps
        self.btc = START
        self.qty = {a: 0 for a in UNIVERSE}
        self.latest = {a: 0 for a in UNIVERSE}
        self.curve = [START]
        self.trades = 0
        self.pending = []  # (asset, side, amount, step)
        self.fills = 0
        self.rejects = {}
        self.log = []

    def equity(self):
        e = self.btc
        for a, q in self.qty.items():
            if q > 0:
                e += value(q, self.latest[a])
        return e

    def run(self, decide):
        last = len(self.steps) - 1
        for k, step in enumerate(self.steps):
            self._fill(k, step)
            for (a, t, o, h, l, c) in step:
                self.latest[a] = c
                line = ('{"asset":"%s","t":%d,"open":"%d","high":"%d",'
                        '"low":"%d","close":"%d","volume":"0"}'
                        % (a, t, o, h, l, c))
                ans = decide(k, line)
                self._decide_one(k, a, c, ans, k == last)
            self.curve.append(self.equity())
        for p in self.pending:
            self._reject(p[0], "after_end")
        self.pending = []
        for a in UNIVERSE:
            q = self.qty[a]
            if q == 0:
                continue
            price = self.latest[a]
            gross = value(q, price)
            got = after_fee(gross)
            self.btc += got
            self.qty[a] = 0
            self.log.append(("close", a, price, q, got))
        self.curve.append(self.btc)

    def _reject(self, asset, reason):
        self.rejects[reason] = self.rejects.get(reason, 0) + 1
        self.log.append(("rejected", asset, reason))

    def _decide_one(self, k, asset, close, ans, is_last):
        try:
            d = json.loads(ans)
        except ValueError:
            self._reject(asset, "malformed")
            return
        # Mirror parseDecision: exactly {"action":"hold"}, or
        # {"action":"buy"|"sell","pct":<int 20..100>}; anything else is malformed.
        if not isinstance(d, dict):
            self._reject(asset, "malformed")
            return
        if d.get("action") == "hold" and set(d) == {"action"}:
            return
        if d.get("action") not in ("buy", "sell") or set(d) != {"action", "pct"}:
            self._reject(asset, "malformed")
            return
        pct = d["pct"]
        if isinstance(pct, bool):
            self._reject(asset, "malformed")
            return
        if isinstance(pct, float):
            if not pct.is_integer():
                self._reject(asset, "malformed")
                return
            pct = int(pct)
        if not isinstance(pct, int) or pct < 20 or pct > 100:
            self._reject(asset, "malformed")
            return
        if is_last:
            self._reject(asset, "after_end")
            return
        want = (self.equity() * pct) // 100
        if d["action"] == "buy":
            waiting = sum(p[2] for p in self.pending if p[1] == "buy")
            if want > self.btc - waiting:
                self._reject(asset, "insufficient_btc")
                return
            self.pending.append((asset, "buy", want, k))
            return
        selling = sum(p[2] for p in self.pending if p[1] == "sell" and p[0] == asset)
        left = self.qty[asset] - selling
        if left <= 0:
            self._reject(asset, "no_position")
            return
        q = (want * PBTC) // close
        if q == 0:
            self._reject(asset, "zero_qty")
            return
        self.pending.append((asset, "sell", min(q, left), k))

    def _fill(self, k, step):
        opens = {a: o for (a, t, o, h, l, c) in step}
        for (asset, side, amount, decided) in self.pending:
            op = opens.get(asset)
            if op is None:
                self._reject(asset, "no_candle")
                continue
            if side == "buy":
                q = (after_fee(amount) * PBTC) // op
                if q == 0:
                    self._reject(asset, "zero_qty")
                    continue
                self.btc -= amount
                self.qty[asset] += q
                self.log.append(("fill", k, asset, "buy", op, q, amount))
            else:
                gross = value(amount, op)
                got = after_fee(gross)
                self.btc += got
                self.qty[asset] -= amount
                self.log.append(("fill", k, asset, "sell", op, amount, got))
            self.trades += 1
        self.pending = []

    def score(self):
        curve = self.curve
        peak = curve[0]
        num, den = 1, 1
        for e in curve:
            if e > peak:
                peak = e
            if e * den < num * peak:
                num, den = e, peak
        final = curve[-1]
        return {
            "final": final,
            "score": (final * num) // den,
            "drawdown_ppm": ((den - num) * 1_000_000) // den,
            "trades": self.trades,
            "fills": self.fills,
            "rejects": dict(self.rejects),
        }


def load_bot(bot_path, params):
    """Load a bot module fresh (its decide(line) -> answer string)."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("bot_under_test", bot_path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["bot_under_test"] = mod
    spec.loader.exec_module(mod)
    for kv in params:
        k, v = kv.split("=", 1)
        setattr(mod, k, int(v))
    # strategy objects read module-level params at decide time; if the bot
    # exposes a reconfigure hook, call it.
    if hasattr(mod, "reconfigure"):
        mod.reconfigure()
    return mod


class SubprocessBot:
    """Drive a real bot program over stdio, one line in, one line out."""

    def __init__(self, cmd):
        import subprocess
        self.p = subprocess.Popen(cmd, shell=True, stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, text=True,
                                  bufsize=1)

    def decide(self, line):
        self.p.stdin.write(line + "\n")
        self.p.stdin.flush()
        return self.p.stdout.readline().rstrip("\n")

    def close(self):
        self.p.stdin.close()
        rc = self.p.wait(timeout=10)
        if rc != 0:
            raise SystemExit("bot exited with code %d" % rc)


def main(argv):
    bot = "main"
    first, last = 0, None
    params = []
    subproc = None
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == "--bot":
            bot = argv[i + 1]
            i += 2
        elif a == "--subprocess":
            subproc = argv[i + 1]
            i += 2
        elif a == "--first":
            first = int(argv[i + 1])
            i += 2
        elif a == "--last":
            last = int(argv[i + 1])
            i += 2
        elif a == "--params":
            params = argv[i + 1].split(",")
            i += 2
        else:
            raise SystemExit("unknown arg: " + a)
    repo = os.path.dirname(os.path.abspath(__file__))
    if subproc:
        b = SubprocessBot(subproc)
        decide = b.decide
        closer = b.close
    else:
        bot_path = os.path.join(repo, bot + ".py") if not bot.endswith(".py") else bot
        mod = load_bot(bot_path, params)
        decide = mod.decide
        closer = lambda: None
    steps = quoted_steps(first, last)
    eng = Engine(steps)
    eng.run(lambda k, line: decide(line))
    closer()
    s = eng.score()
    print("steps=%d score=%.6f final=%.6f drawdown_ppm=%d trades=%d rejects=%s"
          % (len(steps), s["score"] / 1e12, s["final"] / 1e12,
             s["drawdown_ppm"], s["trades"], s["rejects"]))
    return s


if __name__ == "__main__":
    main(sys.argv[1:])
