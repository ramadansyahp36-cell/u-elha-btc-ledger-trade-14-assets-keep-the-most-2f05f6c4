#!/usr/bin/env python3.13
"""Grid search round 2: position sizing, wider exits, entry confirmation."""
import itertools
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import backtest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def run_with(params, first=0, last=None):
    import importlib.util
    spec = importlib.util.spec_from_file_location("bot_tune", os.path.join(REPO, "main.py"))
    mod = importlib.util.module_from_spec(spec)
    sys.modules["bot_tune"] = mod
    spec.loader.exec_module(mod)
    for k, v in params.items():
        setattr(mod, k, v)
    mod.reconfigure()
    steps = backtest.quoted_steps(first, last)
    eng = backtest.Engine(steps)
    eng.run(lambda k, line: mod.decide(line))
    return eng.score()


if __name__ == "__main__":
    results = []
    for buy, buy2, buy3, entry, trail, shock, mom_n, fast, slow in itertools.product(
            (30, 40), (25, 30, 35), (20, 25), (150, 200, 250),
            (300, 500, 100000), (250, 400, 100000), (4, 8), (6, 8), (24, 32)):
        p = dict(P_FAST=fast, P_SLOW=slow, P_MOM_N=mom_n, P_ENTRY_BP=entry,
                 P_TRAIL_BP=trail, P_SHOCK_BP=shock, P_BUY=buy, P_BUY_2=buy2, P_BUY_3=buy3)
        s = run_with(p)
        results.append((s["score"], s["final"], s["drawdown_ppm"], s["trades"], p))
    results.sort(key=lambda r: r[0], reverse=True)
    print("=== top 20 round 2 ===")
    for sc, fn, dd, tr, p in results[:20]:
        print("score=%.4f final=%.4f dd=%.2f%% trades=%d %s" % (
            sc / 1e12, fn / 1e12, dd / 1e4, tr, p))
