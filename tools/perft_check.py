#!/usr/bin/env python3
"""
Correctness test of the fast engine's own board (our testing tool, not submitted).

For N random Chess960 positions (start positions + positions from random games,
biased towards castling, en passant, promotions and checks) it compares our board
with python-chess:
  1. the legal move list, at the root and at every node 1-2 plies below it;
  2. after every move: the Zobrist key, material/PST sums and phase made
     incrementally vs. rebuilt from python-chess's board; the en-passant part of the
     key vs. python-chess's has_legal_en_passant(); unmake restores everything;
  3. fast_evaluate() vs. v5's evaluate() (must be identical);
  4. perft(3) on every position, perft(4) on the first --deep positions.

  python tools/perft_check.py --positions 2000 --deep 200
"""

import argparse
import importlib.util
import random
import sys
from multiprocessing import Pool
from pathlib import Path

import chess

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("fastbot", ROOT / "my_bot" / "bot.py")
B = importlib.util.module_from_spec(spec)
spec.loader.exec_module(B)


def uci(board, m):
    return B.to_chess_move(board, m).uci()


def snapshot(pos):
    return (pos.sq[:], pos.bb[:], pos.occ[:], pos.turn, pos.castle, pos.ep, pos.epz, pos.half,
            pos.key, pos.mg, pos.eg, pos.phase, pos.ksq[:], len(pos.hist))


def check_node(board, pos, depth, errors, where):
    """Compare moves, then recurse `depth` more plies (moves + incremental state)."""
    ours = {}
    for m in pos.legal_moves():
        ours[uci(board, m)] = m
    theirs = {m.uci() for m in board.legal_moves}
    if set(ours) != theirs:
        errors.append(f"{where} {board.fen()} moves: extra {sorted(set(ours) - theirs)} "
                      f"missing {sorted(theirs - set(ours))}")
        return
    if B.fast_evaluate(pos) != B.evaluate(board):
        errors.append(f"{where} {board.fen()} eval {B.fast_evaluate(pos)} != {B.evaluate(board)}")
    if pos.in_check() != board.is_check():
        errors.append(f"{where} {board.fen()} in_check")
    if pos.insufficient_material() != board.is_insufficient_material():
        errors.append(f"{where} {board.fen()} insufficient material")
    if depth == 0:
        return
    before = snapshot(pos)
    in_check = pos.in_check()
    for u, m in ours.items():
        ok = pos.make(m, in_check)
        board.push_uci(u)
        if not ok:
            errors.append(f"{where} {board.fen()} legal move {u} rejected by make")
        ref = B.Position.from_board(board)
        for name in ("key", "mg", "eg", "phase", "castle", "half", "epz", "ep", "turn", "ksq", "sq", "bb", "occ"):
            if getattr(ref, name) != getattr(pos, name):
                errors.append(f"{where} after {u} from {board.fen()}: {name} differs")
                break
        check_node(board, pos, depth - 1, errors, where + " " + u)
        board.pop()
        pos.unmake()
        if snapshot(pos) != before:
            errors.append(f"{where} unmake {u} did not restore {board.fen()}")
            return


def perft_ours(pos, depth):
    if depth == 0:
        return 1
    n = 0
    in_check = pos.in_check()
    for m in pos.gen(False):
        if pos.make(m, in_check):
            n += perft_ours(pos, depth - 1) if depth > 1 else 1
        pos.unmake()
    return n


def perft_theirs(board, depth):
    if depth == 1:
        return board.legal_moves.count()
    n = 0
    for m in board.legal_moves:
        board.push(m)
        n += perft_theirs(board, depth - 1)
        board.pop()
    return n


def kinds(b):
    """Which special cases this position has (for the report and the generator)."""
    tags = set()
    for m in b.legal_moves:
        if b.is_castling(m):
            tags.add("castling")
        if b.is_en_passant(m):
            tags.add("ep")
        if m.promotion:
            tags.add("promotion")
    if b.is_check():
        tags.add("check")
    if b.ep_square is not None and not b.has_legal_en_passant():
        tags.add("ep-square-not-legal")
    return tags


def random_play(b, rng, plies):
    for _ in range(plies):
        moves = list(b.legal_moves)
        if not moves:
            return
        special = [m for m in moves if b.is_castling(m) or b.is_en_passant(m) or m.promotion
                   or b.gives_check(m) or b.piece_type_at(m.from_square) == chess.PAWN]
        b.push(rng.choice(special) if special and rng.random() < 0.6 else rng.choice(moves))


def random_position(rng):
    """A Chess960 start, then random play that prefers pawn moves and special moves.
    Most positions are then played on until one with a chosen special case
    (castling, en passant, promotion, check) turns up."""
    b = chess.Board.from_chess960_pos(rng.randrange(960))
    random_play(b, rng, rng.choice([0, rng.randrange(1, 20), rng.randrange(1, 60), rng.randrange(1, 120)]))
    want = rng.choice(["castling", "ep", "promotion", "check", None])
    if want:
        saved = b.copy()
        for _ in range(150):
            if want in kinds(b) or b.is_game_over():
                break
            random_play(b, rng, 1)
        if want not in kinds(b):
            b = saved
    return b


# Hand-made edge cases (our own), always tested first, with perft(4).
TRICKY = [
    "8/8/8/K2pP2r/8/8/8/7k w - d6 0 1",          # en passant would expose the king on the rank
    "8/6b1/8/3pP3/8/2K5/8/7k w - d6 0 1",        # capturing pawn pinned on a diagonal
    "8/8/8/3pP3/4K3/8/8/7k w - d6 0 1",          # en passant takes the checking pawn
    "7k/8/8/8/3Pp3/8/8/K6Q b - d3 0 1",          # en passant for Black, king on the long diagonal
    "1k6/8/8/8/8/8/8/RK6 w A - 0 1",             # king b1 + rook a1: a-side castling
    "1kr5/8/8/8/8/8/8/RK6 w A - 0 1",            # ... but c1 is attacked
    "4k3/8/8/8/8/8/8/6KR w H - 0 1",             # king stays on g1, rook h1 -> f1
    "4k3/8/8/8/8/8/8/5KR1 w G - 0 1",            # king and rook swap squares
    "4k3/8/8/8/8/8/8/rRK5 w B - 0 1",            # after castling the a1 rook would attack c1
    "4k3/8/8/8/8/8/8/1RK4r w B - 0 1",           # rook on h1 x-rays through the king's square
    "rk5r/8/8/8/8/8/8/RK5R w AHah - 0 1",        # both sides, both wings, king on b-file
    "r5kr/pppppppp/8/8/8/8/PPPPPPPP/R5KR b AHah - 0 1",
    "2r1k2r/1P6/8/8/8/8/6p1/R3K2R w KQk - 0 1",  # promotions with capture, castling
    "4k3/8/8/2pP4/8/8/8/4K3 w - c6 0 1",
    "r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 99 1",     # half-move clock near 100
    # insufficient material: drawn / not drawn pairs
    "8/8/4k3/8/8/2N5/4K3/8 w - - 0 1",           # K+N v K: dead
    "8/8/4k3/8/8/2NN4/4K3/8 w - - 0 1",          # K+N+N v K: not dead
    "8/8/4k3/3q4/8/2N5/4K3/8 w - - 0 1",         # K+N v K+Q: not dead (Q side can mate)
    "8/8/4k3/3n4/8/2N5/4K3/8 w - - 0 1",         # K+N v K+N: not dead
    "8/8/2b1k3/8/8/2B5/4K3/8 w - - 0 1",         # bishops on one colour: dead
    "8/8/3bk3/8/8/2B5/4K3/8 w - - 0 1",          # opposite colours: not dead
    "8/8/4k3/8/8/2BB4/4K3/8 w - - 0 1",          # two bishops: not dead
    "8/8/4k3/8/8/8/4K3/8 w - - 0 1",             # bare kings
    "8/8/4k3/8/8/2B5/4KN2/8 w - - 0 1",          # B+N: not dead
]


def job(args):
    i, seed, deep = args
    rng = random.Random(seed)
    board = chess.Board(TRICKY[i], chess960=True) if i < len(TRICKY) else random_position(rng)
    if board.is_game_over():
        board = chess.Board.from_chess960_pos(rng.randrange(960))
    # Keep the en-passant square even when no legal capture exists (tests that case too).
    b = chess.Board(board.fen(en_passant="fen"), chess960=True)
    pos = B.Position.from_board(b)
    errors = []
    check_node(b, pos, 2, errors, f"#{i}")
    tags = kinds(b)
    depths = [3] + ([4] if deep or i < len(TRICKY) else [])
    for d in depths:
        a, t = perft_ours(pos, d), perft_theirs(b, d)
        if a != t:
            errors.append(f"#{i} {b.fen()} perft({d}) ours {a} python-chess {t}")
    return i, errors, tags, depths


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--positions", type=int, default=2000)
    ap.add_argument("--deep", type=int, default=200, help="how many positions also get perft(4)")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--workers", type=int, default=4)
    args = ap.parse_args()
    jobs = [(i, args.seed * 1_000_003 + i, i < args.deep) for i in range(args.positions)]
    all_errors, counts, deep_done = [], {}, 0
    with Pool(args.workers) as pool:
        for i, errors, tags, depths in pool.imap_unordered(job, jobs, chunksize=4):
            all_errors += errors
            for t in tags:
                counts[t] = counts.get(t, 0) + 1
            deep_done += 4 in depths
    print(f"{args.positions} positions (perft(3) on all, perft(4) on {deep_done}); "
          f"positions with: {dict(sorted(counts.items()))}")
    if all_errors:
        print(f"FAILED: {len(all_errors)} errors")
        for e in all_errors[:30]:
            print("  " + e)
        sys.exit(1)
    print("PASSED: move lists, keys, incremental scores, evaluation and perft all match python-chess")


if __name__ == "__main__":
    main()
