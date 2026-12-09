#!/usr/bin/env python3
"""
Illegal-move / fallback hunt for the fast engine (our testing tool, not submitted).

Plays games IN ONE PROCESS (like the arena's worker: the board is rebuilt from the
start position + move list before every move) between my_bot and an opponent
(v5, or a random mover for odd positions: underpromotions, bare kings ...),
at mixed time limits. After every move of my_bot it checks:
  * the move is legal (python-chess),
  * the fast engine made it (no fallback to v5, and why if there was one),
  * the think time.

  python tools/stress.py --games 100 --opponent v5
  python tools/stress.py --games 200 --opponent random
"""

import argparse
import importlib.util
import random
import sys
import time
from pathlib import Path

import chess

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from core.positions import pick_positions   # noqa: E402


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--games", type=int, default=50)
    ap.add_argument("--opponent", default="v5", choices=["v5", "random", "self"])
    ap.add_argument("--times", default="0.05,0.1,0.25", help="time limits to cycle through")
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--max-plies", type=int, default=300)
    args = ap.parse_args()
    bot = load("my_bot/bot.py", "fastbot")
    opp = load("versions/v5.py", "v5") if args.opponent == "v5" else bot
    rng = random.Random(args.seed)
    times = [float(t) for t in args.times.split(",")]
    moves_checked = illegal = fallbacks = 0
    max_ratio = 0.0
    results = {}
    t_start = time.time()
    for g, pid in enumerate(pick_positions(args.games, args.seed)):
        limit = times[g % len(times)]
        start = chess.Board.from_chess960_pos(pid)
        start_fen = start.fen()
        ucis = []
        bot_white = g % 2 == 0
        board = chess.Board(start_fen, chess960=True)
        while not board.is_game_over() and len(ucis) < args.max_plies:
            b = chess.Board(start_fen, chess960=True)          # rebuilt, like the arena
            for u in ucis:
                b.push_uci(u)
            if (b.turn == chess.WHITE) == bot_white:
                t = time.perf_counter()
                m = bot.get_move(b, limit)
                el = time.perf_counter() - t
                max_ratio = max(max_ratio, el / limit)
                moves_checked += 1
                if m not in board.legal_moves:
                    illegal += 1
                    print(f"ILLEGAL game {g} {m} in {board.fen()}")
                    break
                if "fallback" in bot.LAST_INFO:
                    fallbacks += 1
                    print(f"FALLBACK game {g}: {bot.LAST_INFO['fallback']} at {board.fen()}")
            elif args.opponent == "random":
                m = rng.choice(list(b.legal_moves))
            else:
                m = opp.get_move(b, limit)
            board.push(m)
            ucis.append(m.uci())
        r = board.result(claim_draw=False) if board.is_game_over() else "*"
        results[r] = results.get(r, 0) + 1
        print(f"game {g + 1}/{args.games} pos {pid} {limit}s plies {len(ucis)} {r} "
              f"(checked {moves_checked}, illegal {illegal}, fallbacks {fallbacks})", flush=True)
    print(f"\n{args.games} games vs {args.opponent} in {time.time() - t_start:.0f}s: {results}")
    print(f"moves checked {moves_checked}, illegal {illegal}, fallbacks {fallbacks}, "
          f"max think time {max_ratio:.0%} of the limit")
    import resource
    print(f"peak memory (RSS) of this process: {resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024:.0f} MB "
          f"(fast TT {len(bot.FAST_TT)} entries, eval cache {len(bot.EVAL_CACHE)})")
    sys.exit(1 if illegal or fallbacks else 0)


if __name__ == "__main__":
    main()
