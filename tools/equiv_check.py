#!/usr/bin/env python3
"""
Fixed-depth search: the fast engine (my_bot) vs. v5 (versions/v5.py) on the 40 bench
positions (our testing tool, not submitted).

The fast engine is a port of v5's search and evaluation, so at a fixed depth it should
find the same best move with the same score, visiting the same number of nodes. One
thing differs by design: equal-scored moves (same ordering key) are tried in the
order each move generator produces them. With --canonical, both engines break such
ties the same way (by from/to/promotion), which must make the two searches identical.

  python tools/equiv_check.py --depth 4 --canonical
  python tools/equiv_check.py --depth 4 --canonical --staged   # + TT move before generation
  python tools/equiv_check.py --depth 4             # as they really play
"""

import argparse
import sys
import time
from pathlib import Path

import chess

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
from bench import load, make_positions        # noqa: E402


def canonical(v5, fast):
    old5, oldf = v5.Searcher.order, fast.FastSearcher.order

    def order5(self, board, moves, ply, first=None):
        moves = sorted(moves, key=lambda m: m.from_square | m.to_square << 6 | (m.promotion or 0) << 12)
        return old5(self, board, moves, ply, first)

    def orderf(self, pos, moves, ply, first=None):
        return oldf(self, pos, sorted(moves, key=lambda m: m & 0x7FFF), ply, first)

    oldc = fast.FastSearcher.order_captures

    def orderc(self, pos, moves):
        return oldc(self, pos, sorted(moves, key=lambda m: m & 0x7FFF))

    v5.Searcher.order, fast.FastSearcher.order = order5, orderf
    fast.FastSearcher.order_captures = orderc


def run_v5(v5, fen, depth):
    b = chess.Board(fen, chess960=True)
    v5.TT.clear()
    s = v5.Searcher()
    s.deadline = float("inf")
    s.set_game(b)
    ordered = s.order(b, list(b.legal_moves), 0)
    out = []
    for d in range(1, depth + 1):
        score, ordered = s.root(b, d, ordered)
        out.append((score, ordered[0].uci(), s.nodes))
    return out


def run_fast(fast, fen, depth):
    b = chess.Board(fen, chess960=True)
    fast.FAST_TT.clear()
    fast.EVAL_CACHE.clear()
    s = fast.FastSearcher()
    s.deadline = float("inf")
    s.set_game(b)
    pos = fast.Position.from_board(b)
    ordered = s.order(pos, pos.legal_moves(), 0)
    out = []
    for d in range(1, depth + 1):
        score, ordered = s.root(pos, d, ordered)
        out.append((score, fast.to_chess_move(b, ordered[0]).uci(), s.nodes))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--depth", type=int, default=4)
    ap.add_argument("--canonical", action="store_true")
    ap.add_argument("--fast", default="my_bot")
    ap.add_argument("--staged", action="store_true",
                    help="with --canonical: keep the TT-move-first change (otherwise v5's exact order)")
    args = ap.parse_args()
    v5, fast = load("versions/v5.py"), load(args.fast)
    fens = make_positions(v5)
    if args.canonical:
        canonical(v5, fast)
        fast.FastSearcher.staged = args.staged
        fast.FastSearcher.v6_rules = False     # v5 has no insufficient-material draw
    same_move = same_score = same_nodes = 0
    t5 = tf = 0.0
    n5 = nf = 0
    for i, fen in enumerate(fens):
        t = time.perf_counter()
        a = run_v5(v5, fen, args.depth)
        t5 += time.perf_counter() - t
        t = time.perf_counter()
        b = run_fast(fast, fen, args.depth)
        tf += time.perf_counter() - t
        n5 += a[-1][2]
        nf += b[-1][2]
        same_move += a[-1][1] == b[-1][1]
        same_score += a[-1][0] == b[-1][0]
        same_nodes += a[-1][2] == b[-1][2]
        flag = "" if a == b else "   <-- differs"
        print(f"{i:2} v5 {a[-1]}  fast {b[-1]}{flag}")
        if a != b and args.canonical:
            print("     per depth v5  ", a)
            print("     per depth fast", b)
    n = len(fens)
    print(f"\ndepth {args.depth}, {n} positions: same best move {same_move}/{n}, same score {same_score}/{n}, "
          f"same node count {same_nodes}/{n}")
    print(f"v5:   {n5} nodes in {t5:.1f}s = {n5 / t5:.0f} nodes/s")
    print(f"fast: {nf} nodes in {tf:.1f}s = {nf / tf:.0f} nodes/s  (speed x{(nf / tf) / (n5 / t5):.2f})")


if __name__ == "__main__":
    main()
