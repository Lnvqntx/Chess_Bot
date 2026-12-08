#!/usr/bin/env python3
"""
Endgame conversion test (our testing tool, not part of the submission).

Plays won endgames (big material lead, few pieces) with bot A on the winning side and
bot B defending, under the referee's rules (threefold repetition, 50-move rule and the
200-ply limit all count as draws; the ply count starts at 0 here). Counts how many A
converts, and how fast. Used to test the v5 mop-up term:
  python tools/convert.py my_bot/bot.py versions/v4.py
"""
import importlib.util
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import chess

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from core.referee import game_over   # noqa: E402

# Winning side always to move; White is winning in the first half, Black in the second.
FENS = [
    "8/8/8/4k3/8/8/8/R3K3 w - - 0 1",            # K+R vs K
    "8/8/3k4/8/8/8/8/4K2Q w - - 0 1",            # K+Q vs K
    "8/8/8/3k4/8/8/8/2B1KB2 w - - 0 1",          # K+B+B vs K
    "4k3/8/8/8/8/8/4P3/4K3 w - - 0 1",           # K+P vs K (winning: king can support)
    "8/8/2k5/8/8/3K4/8/5BN1 w - - 0 1",          # K+B+N vs K
    "8/2k5/8/3r4/8/8/4Q3/4K3 w - - 0 1",         # K+Q vs K+R
    "8/8/8/4k3/8/8/8/r3K3 b - - 0 1",            # mirrored-ish, Black winning
    "4k2q/8/8/8/8/3K4/8/8 b - - 0 1",
    "2b1kb2/8/8/8/3K4/8/8/8 b - - 0 1",
    "4k3/4p3/8/8/8/8/8/4K3 b - - 0 1",
    "5bn1/8/3k4/8/8/2K5/8/8 b - - 0 1",
    "4k3/4q3/8/8/3R4/8/2K5/8 b - - 0 1",
]


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def play(args):
    a_path, b_path, fen, t = args
    a, b = load(a_path, "bot_a"), load(b_path, "bot_b")
    board = chess.Board(fen)
    winner = board.turn
    while True:
        o = game_over(board)
        if o is not None:
            return fen, (1 if o.winner == winner else 0), len(board.move_stack)
        if len(board.move_stack) >= 200:
            return fen, 0, 200
        bot = a if board.turn == winner else b
        board.push(bot.get_move(board, t))


def main():
    a, b = sys.argv[1], sys.argv[2]
    t = float(sys.argv[3]) if len(sys.argv) > 3 else 0.25
    t0 = time.time()
    with ProcessPoolExecutor(3) as ex:
        res = list(ex.map(play, [(a, b, f, t) for f in FENS]))
    for fen, won, plies in res:
        print(f"  {'WIN ' if won else 'draw'} {plies:4} plies  {fen}")
    print(f"{Path(a).name} converts {sum(r[1] for r in res)}/{len(res)} vs {Path(b).name}  ({time.time() - t0:.0f}s)")


if __name__ == "__main__":
    main()
