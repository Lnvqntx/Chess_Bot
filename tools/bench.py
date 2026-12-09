#!/usr/bin/env python3
"""
Speed benchmark for a bot file (our testing tool, not part of the submission).

Measures two things on the same fixed set of positions:
  1. evaluate() calls per second (the evaluation alone);
  2. search speed: nodes (positions visited) per second in a fixed-depth search.
     The node count itself also changes with the evaluation (different move
     ordering and cut-offs), so both the count and the speed are printed.

Positions: 10 Chess960 starts (fixed seed), each also played forward 16, 32 and
48 plies by a cheap fixed-depth search, so openings, middlegames and endgames
are all included. Everything is deterministic: same positions every run.

  python tools/bench.py my_bot versions/v2.py --depth 4
  python tools/bench.py my_bot versions/v3.py --time 0.25   # also: average depth reached by get_move()
"""

import argparse
import importlib.util
import sys
import time
from pathlib import Path

import chess

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from core.positions import pick_positions   # noqa: E402


def load(path):
    p = Path(path)
    if not p.is_absolute():
        p = ROOT / p
    if p.is_dir():
        p = p / "bot.py"
    spec = importlib.util.spec_from_file_location("bot_" + p.stem + str(abs(hash(str(p)))), p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def make_positions(mod):
    """Fixed positions: Chess960 starts, plus the same games played on by a depth-2 search."""
    fens = []
    for pid in pick_positions(10, 12345):
        b = chess.Board.from_chess960_pos(pid)
        fens.append(b.fen())
        for ply in range(48):
            if b.is_game_over():
                break
            s = mod.Searcher()
            s.deadline = float("inf")
            mod.TT.clear()
            _, ordered = s.root(b, 2, s.order(b, list(b.legal_moves), 0))
            b.push(ordered[0])
            if ply in (15, 31, 47):
                fens.append(b.fen())
    return fens


def bench(mod, fens, depth):
    boards = [chess.Board(f, chess960=True) for f in fens]
    # 1. evaluate() alone
    n = 0
    t0 = time.perf_counter()
    fast = hasattr(mod, "FastSearcher")
    items = [mod.Position.from_board(b) for b in boards] if fast else boards
    evaluate = mod._evaluate if fast else mod.evaluate       # (fast: without the cache)
    while time.perf_counter() - t0 < 1.0:
        for b in items:
            evaluate(b)
        n += len(items)
    eval_rate = n / (time.perf_counter() - t0)
    # 2. fixed-depth search
    nodes = 0
    t0 = time.perf_counter()
    if hasattr(mod, "FastSearcher"):           # v6+: the fast engine on its own board
        for b in boards:
            mod.FAST_TT.clear()
            mod.EVAL_CACHE.clear()
            s = mod.FastSearcher()
            s.deadline = float("inf")
            s.set_game(b)
            pos = mod.Position.from_board(b)
            ordered = s.order(pos, pos.legal_moves(), 0)
            for d in range(1, depth + 1):
                _, ordered = s.root(pos, d, ordered)
            nodes += s.nodes
        return eval_rate, nodes, time.perf_counter() - t0
    for b in boards:
        mod.TT.clear()
        s = mod.Searcher()
        s.deadline = float("inf")
        s.set_game(b)
        ordered = s.order(b, list(b.legal_moves), 0)
        for d in range(1, depth + 1):
            _, ordered = s.root(b, d, ordered)
        nodes += s.nodes
    t = time.perf_counter() - t0
    return eval_rate, nodes, t


def timed(mod, fens, time_limit):
    """Call get_move() on every position with a real time limit (TT emptied before
    each, as positions are unrelated). Returns average depth reached (the last
    finished depth, from the bot's LAST_INFO) and the total search time."""
    depths = []
    t0 = time.perf_counter()
    for f in fens:
        b = chess.Board(f, chess960=True)
        mod.TT.clear()
        if hasattr(mod, "FAST_TT"):
            mod.FAST_TT.clear()
            mod.EVAL_CACHE.clear()
        mod.LAST_INFO.clear()
        mod.get_move(b, time_limit)
        depths.append(mod.LAST_INFO.get("depth", 0))
    return sum(depths) / len(depths), time.perf_counter() - t0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("bots", nargs="+")
    ap.add_argument("--depth", type=int, default=4)
    ap.add_argument("--time", type=float, default=0.0, help="also measure average depth reached at this time/move")
    args = ap.parse_args()
    mods = [load(b) for b in args.bots]
    fens = make_positions(mods[-1])
    print(f"{len(fens)} positions, search depth {args.depth}")
    for name, mod in zip(args.bots, mods):
        eval_rate, nodes, t = bench(mod, fens, args.depth)
        print(f"{name:28} eval {eval_rate:8.0f}/s | search {nodes:7} nodes in {t:5.1f}s = {nodes / t:6.0f} nodes/s")
        if args.time > 0:
            avg_depth, tt = timed(mod, fens, args.time)
            print(f"{'':28} get_move at {args.time}s: average depth {avg_depth:.2f} ({tt:.1f}s for {len(fens)} moves)")


if __name__ == "__main__":
    main()
