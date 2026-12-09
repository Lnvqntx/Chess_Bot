#!/usr/bin/env python3
"""
Counts TT hash collisions in v5 (our testing tool, not submitted). v5 keys its TT by
Python's hash() of python-chess's _transposition_key(). Python hashes ints modulo
2**61 - 1, so bits 61, 62, 63 (f8, g8, h8) hash like bits 0, 1, 2 (a1, b1, c1):
two positions that differ only by a piece on f8 vs a1 (etc.) get the same key and
share TT entries. The fast engine's Zobrist keys do not have this problem. This
tool searches the bench positions with v5 and reports every TT hit whose stored
position is a different one.

  python tools/v5_collisions.py --depth 4 --only 19,26,31,39
"""
import argparse
import sys
from pathlib import Path

import chess

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
from bench import load, make_positions        # noqa: E402


class SpyTT(dict):
    board = None

    def __init__(self):
        super().__init__()
        self.fens = {}
        self.collisions = []

    def get(self, key, default=None):
        e = dict.get(self, key, default)
        if e is not None:
            here = self.board.fen()
            stored = self.fens[key]
            if stored.split(" ")[:4] != here.split(" ")[:4]:
                self.collisions.append((stored, here))
        return e

    def __setitem__(self, key, value):
        self.fens[key] = self.board.fen()
        dict.__setitem__(self, key, value)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--depth", type=int, default=4)
    ap.add_argument("--only", default="")
    args = ap.parse_args()
    v5 = load("versions/v5.py")
    fens = make_positions(v5)
    orig = v5.Searcher.negamax

    def negamax(self, board, *a):
        v5.TT.board = board
        return orig(self, board, *a)

    v5.Searcher.negamax = negamax
    only = {int(x) for x in args.only.split(",") if x}
    for i, fen in enumerate(fens):
        if only and i not in only:
            continue
        v5.TT = SpyTT()
        b = chess.Board(fen, chess960=True)
        s = v5.Searcher()
        s.deadline = float("inf")
        s.set_game(b)
        ordered = s.order(b, list(b.legal_moves), 0)
        for d in range(1, args.depth + 1):
            _, ordered = s.root(b, d, ordered)
        c = v5.TT.collisions
        print(f"{i:2}: {len(c)} TT hits on a different position" + (f", e.g. {c[0][0]}  vs  {c[0][1]}" if c else ""))


if __name__ == "__main__":
    main()
