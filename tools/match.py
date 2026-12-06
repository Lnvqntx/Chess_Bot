#!/usr/bin/env python3
"""
Bot-vs-bot match runner (our testing tool, not part of the submission).

Plays A vs B over many Chess960 positions using the OFFICIAL referee from core/.
Every position is played twice with colours swapped, so neither bot gets a
lucky start. Prints the score, an Elo estimate, and every timeout / crash.

Examples (run from the repo root):
  python tools/match.py --a my_bot --b level2 --pairs 10
  python tools/match.py --a my_bot --b versions/v1.py --pairs 25 --time 0.25
  python tools/match.py --a my_bot --b level2 --pairs 5 --variant threecheck
  python tools/match.py --a my_bot --b stockfish1500 --pairs 5

Names you can use for --a / --b: random, greedy, level1, level2,
stockfish-skill0, stockfish1320, stockfish1500, stockfish2100, stockfish2800,
or a path to a bot file / folder.
"""

import argparse
import math
import random
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.bot_runner import BotProcess          # noqa: E402
from core.positions import pick_positions        # noqa: E402
from core.referee import play_game               # noqa: E402

NAMED = {
    "random": ROOT / "examples" / "random_bot.py",
    "greedy": ROOT / "examples" / "greedy_bot.py",
    "level1": ROOT / "house_bots" / "level1.py",
    "level2": ROOT / "house_bots" / "level2.py",
    "stockfish-skill0": ROOT / "practice" / "stockfish_skill0.py",
    "stockfish1320": ROOT / "practice" / "stockfish1320.py",
    "stockfish1500": ROOT / "practice" / "stockfish1500.py",
    "stockfish2100": ROOT / "practice" / "stockfish2100.py",
    "stockfish2800": ROOT / "practice" / "stockfish2800.py",
}


def resolve(spec):
    p = NAMED.get(spec)
    if p is None:
        p = Path(spec)
        if not p.is_absolute():
            p = ROOT / p
    return p


def label(spec):
    return Path(spec).stem if spec not in NAMED else spec


def elo(score):
    score = min(max(score, 1e-3), 1 - 1e-3)
    return -400 * math.log10(1 / score - 1)


def run_one(a, b, a_white, pos, t, variant, quiet):
    na, nb = "A:" + label(a), "B:" + label(b)
    pa = BotProcess(resolve(a), name=na, stderr=None if not quiet else -3)   # -3 = DEVNULL
    pb = BotProcess(resolve(b), name=nb, stderr=None if not quiet else -3)
    white, black = (pa, pb) if a_white else (pb, pa)
    res = play_game(white, black, pos, time_limit=t, variant=variant)
    return res, a_white, na


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--a", default="my_bot")
    ap.add_argument("--b", default="level2")
    ap.add_argument("--pairs", type=int, default=10, help="positions; each is played twice (colours swapped)")
    ap.add_argument("--time", type=float, default=0.25)
    ap.add_argument("--workers", type=int, default=2, help="games in parallel (keep <= CPU cores)")
    ap.add_argument("--variant", default="standard")
    ap.add_argument("--seed", type=int, default=None)
    ap.add_argument("--pgn", help="save all games here")
    ap.add_argument("--show-prints", action="store_true", help="show the bots' print() output")
    args = ap.parse_args()

    seed = args.seed if args.seed is not None else random.randrange(10**6)
    positions = pick_positions(args.pairs, seed)
    jobs = [(p, aw) for p in positions for aw in (True, False)]
    print(f"{label(args.a)} vs {label(args.b)} | {len(jobs)} games | {args.time}s/move | "
          f"variant={args.variant} | seed={seed}")

    w = d = l = 0
    problems, pgns, a_times = [], [], []
    t0 = time.time()
    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = [ex.submit(run_one, args.a, args.b, aw, p, args.time, args.variant, not args.show_prints)
                for p, aw in jobs]
        for i, f in enumerate(as_completed(futs), 1):
            res, a_white, na = f.result()
            s = res.score_for(a_white)
            if s == 1:
                w += 1
            elif s == 0.5:
                d += 1
            else:
                l += 1
            a_times += res.think_times.get(na, [])
            if any(k in res.reason for k in ("timeout", "crash", "illegal", "invalid", "load")):
                problems.append(f"pos {res.position_id}: {res.reason} {res.error[:150]}")
            pgns.append(res.pgn)
            colour = "W" if a_white else "B"
            print(f"  [{i:3}/{len(jobs)}] pos {res.position_id:3} A={colour} {res.result:7} {res.reason:22} "
                  f"plies={res.plies:3} | running: +{w} ={d} -{l}", flush=True)

    n = w + d + l
    score = (w + 0.5 * d) / n
    print(f"\nRESULT {label(args.a)}: +{w} ={d} -{l}  score {score:.1%}  (Elo diff ~ {elo(score):+.0f})"
          f"  in {time.time() - t0:.0f}s")
    if a_times:
        print(f"A think time: avg {sum(a_times)/len(a_times):.3f}s  max {max(a_times):.3f}s  (limit {args.time}s)")
    if problems:
        print("PROBLEMS:")
        for p in problems:
            print("  " + p)
    else:
        print("No timeouts / crashes / illegal moves.")
    if args.pgn:
        Path(args.pgn).write_text("\n\n".join(pgns))


if __name__ == "__main__":
    main()
