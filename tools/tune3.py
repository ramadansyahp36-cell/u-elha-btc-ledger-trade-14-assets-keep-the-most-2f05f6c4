#!/usr/bin/env python3.13
"""Grid search round 3: cross-sectional confirmation + 6h momentum filter."""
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
    base = dict(P_FAST=8, P_SLOW=24, P_MOM_N=4, P_ENTRY_BP=150, P_TRAIL_BP=500,
                P_SHOCK_BP=250, P_BUY=40, P_BUY_2=35, P_BUY_3=20)
    results = []
    for xsect, xbp, m24, entry, trail in itertools.product(
            (0, 2), (50, 100, 150), (0, 80, 120), (150, 200), (300, 500)):
        p = dict(base, P_XSECT=xsect, P_XSECT_BP=xbp, P_MOM24_BP=m24,
                 P_ENTRY_BP=entry, P_TRAIL_BP=trail)
        s = run_with(p)
        results.append((s["score"], s["final"], s["drawdown_ppm"], s["trades"], p))
    results.sort(key=lambda r: r[0], reverse=True)
    print("=== top 20 round 3 ===")
    for sc, fn, dd, tr, p in results[:20]:
        print("score=%.4f final=%.4f dd=%.2f%% trades=%d %s" % (
            sc / 1e12, fn / 1e12, dd / 1e4, tr, p))
