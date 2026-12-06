#!/usr/bin/env python3.13
"""Grid-search the strategy parameters in-process against the exact backtest
engine, then walk-forward check the best candidates (first half / second half).

Usage: python3 tools/tune.py [coarse|fine]
"""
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


def report(name, params, first=0, last=None):
    s = run_with(params, first, last)
    print("%-28s score=%.4f final=%.4f dd=%.2f%% trades=%d" % (
        name, s["score"] / 1e12, s["final"] / 1e12,
        s["drawdown_ppm"] / 1e4, s["trades"]))
    return s


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "coarse"
    base = {}
    if mode == "coarse":
        grid = []
        for fast, slow, mom_n, entry, trail, shock in itertools.product(
                (4, 6, 8), (16, 24, 32), (4, 8, 12), (60, 100, 150),
                (120, 200, 300), (150, 250)):
            grid.append(dict(P_FAST=fast, P_SLOW=slow, P_MOM_N=mom_n,
                             P_ENTRY_BP=entry, P_TRAIL_BP=trail, P_SHOCK_BP=shock))
        results = []
        for p in grid:
            s = run_with(p)
            results.append((s["score"], s["final"], s["drawdown_ppm"], s["trades"], p))
        results.sort(key=lambda r: r[0], reverse=True)
        print("=== top 15 full-window (coarse) ===")
        for sc, fn, dd, tr, p in results[:15]:
            print("score=%.4f final=%.4f dd=%.2f%% trades=%d %s" % (
                sc / 1e12, fn / 1e12, dd / 1e4, tr, p))
    else:
        print("fine mode: pass explicit candidates in code")
