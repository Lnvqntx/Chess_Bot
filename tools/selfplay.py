#!/usr/bin/env python3
"""
Self-play data for Texel tuning (our testing tool, not part of the submission).

Plays many fast games of our own bot against itself and writes "quiet" positions
together with the final result of the game they came from. No other engine is used:
the labels are only the results of our own games.

  python tools/selfplay.py --games 3000 --time 0.04 --procs 4 --out tools/data/selfplay.txt

How a game is played:
  * a random Chess960 start (0-959);
  * the first 2-4 plies are random legal moves, so games from the same start differ
    (the bot itself is deterministic). These plies are never recorded;
  * then the bot plays both sides with --time seconds per move;
  * the game ends exactly as in the referee (core/referee.py): checkmate, stalemate,
    insufficient material, threefold repetition, 50-move rule, or the 200-ply limit
    (a draw).

Which positions are recorded (ply >= --skip, default 8, so not the opening):
  * not in check, and
  * QUIET: the bot's quiescence search gives the same score as its static evaluation,
    i.e. no capture changes the picture. The evaluation is meant to judge quiet
    positions; in the middle of an exchange it is wrong on purpose (the search fixes that).
Output: one line per position, "FEN;result", result from White's view: 1, 0.5 or 0.
"""

import argparse
import importlib.util
import multiprocessing as mp
import random
import sys
import time
from pathlib import Path

import chess

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from core.referee import game_over        # noqa: E402  (the official end-of-game rules)
from core import config                   # noqa: E402


def load_bot(path):
    spec = importlib.util.spec_from_file_location("selfplay_bot", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def is_quiet(bot, board):
    """Not in check, and quiescence search = static evaluation."""
    if board.is_check():
        return False
    s = bot.Searcher()
    s.deadline = time.perf_counter() + 10.0
    stand = bot.evaluate(board)
    q = s.quiesce(board, -bot.INF, bot.INF, 0, 8)
    return q == stand


def play_one(bot, rng, t, skip):
    board = chess.Board.from_chess960_pos(rng.randrange(960))
    board.chess960 = True
    for _ in range(rng.randint(2, 4)):                     # random opening plies
        moves = list(board.legal_moves)
        if not moves:
            break
        board.push(rng.choice(moves))
    bot.TT.clear()
    fens = []
    result = None
    while True:
        outcome = game_over(board)
        if outcome is not None:
            result = {chess.WHITE: 1.0, chess.BLACK: 0.0, None: 0.5}[outcome.winner]
            break
        if board.ply() >= config.MAX_PLIES:
            result = 0.5
            break
        if board.ply() >= skip and is_quiet(bot, board):
            fens.append(board.fen())
        board.push(bot.get_move(board, t))
    return [(f, result) for f in fens]


def worker(args):
    wid, games, t, skip, out, seed, bot_path = args
    bot = load_bot(bot_path)
    rng = random.Random(seed * 1000 + wid)
    with open(f"{out}.part{wid}", "w") as fh:
        for g in range(games):
            for fen, res in play_one(bot, rng, t, skip):
                fh.write(f"{fen};{res}\n")
            fh.flush()
            if wid == 0 and g % 20 == 0:
                print(f"worker 0: game {g}/{games}", flush=True)
    return wid


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--games", type=int, default=3000, help="total games")
    ap.add_argument("--time", type=float, default=0.04, help="seconds per move")
    ap.add_argument("--procs", type=int, default=4)
    ap.add_argument("--skip", type=int, default=8, help="do not record the first plies")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--bot", default=str(ROOT / "my_bot" / "bot.py"))
    ap.add_argument("--out", default=str(ROOT / "tools" / "data" / "selfplay.txt"))
    args = ap.parse_args()
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    per = args.games // args.procs
    jobs = [(w, per, args.time, args.skip, args.out, args.seed, args.bot) for w in range(args.procs)]
    t0 = time.time()
    with mp.Pool(args.procs) as pool:
        for w in pool.imap_unordered(worker, jobs):
            print(f"worker {w} done", flush=True)
    n = 0
    with open(args.out, "w") as fh:
        for w in range(args.procs):
            part = Path(f"{args.out}.part{w}")
            text = part.read_text()
            n += text.count("\n")
            fh.write(text)
            part.unlink()
    print(f"{n} positions from {per * args.procs} games in {time.time() - t0:.0f}s -> {args.out}")


if __name__ == "__main__":
    main()
