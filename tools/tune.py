#!/usr/bin/env python3
"""
Texel tuning of the evaluation weights (our testing tool, not part of the submission).

  python tools/tune.py --data tools/data/selfplay.txt            # tune, print the new weights
  python tools/tune.py --data tools/data/selfplay.txt --write    # ... and write them into my_bot/bot.py

THE IDEA (Texel's tuning method)
  We have many quiet positions from our own self-play games, each with the result
  of its game (1 = White won, 0.5 = draw, 0 = Black won). A good evaluation should
  PREDICT that result: the higher the score, the likelier a White win. We turn a
  score (centipawns) into an expected result with a logistic curve
        predicted = 1 / (1 + 10 ** (-K * eval / 400))
  and measure the error as the mean squared difference between predicted and actual
  results over all positions. Tuning = finding the weights with the smallest error.

STEPS
  1. Features. Our evaluation is a weighted SUM: eval = sum_i weight_i * feature_i(position)
     (piece counts, piece-square rule counts, passed pawns by rank, ... each blended by
     the game phase). We get every feature_i straight from bot.py's own evaluate():
     set ALL tuned weights to 0, set only weight i to a big number S, rebuild the tables
     and evaluate every position; feature_i = eval / S. So the tuner can never disagree
     with the bot about what a weight means. (Check: features @ current weights must
     reproduce evaluate() to within rounding; printed as "max diff".)
  2. K. With the current weights fixed, find the K that best fits the results
     (it converts our centipawn scale to win probability).
  3. Weights. With K fixed, minimise the error by gradient descent (Adam, numpy),
     starting from the current weights. 10% of the positions are held out and never
     used for fitting: if their error drops too, the new weights generalise and are
     not just memorising the training games.
  4. Round to whole centipawns and (with --write) put them back into bot.py.
"""

import argparse
import importlib.util
import json
import random
import re
import sys
import time
from pathlib import Path

import chess
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
BOT = ROOT / "my_bot" / "bot.py"
S = 2400.0          # probe value for one weight (big, so integer rounding in evaluate() is negligible)


def load_bot(path):
    spec = importlib.util.spec_from_file_location("tuned_bot", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


PIECE_NAMES = ["-", "pawn", "knight", "bishop", "rook", "queen", "king"]


def weight_slots(bot):
    """List of (name, index) for every tuned number: index is None for a plain number,
    i for a list, (piece, i) for a per-piece table. Lists are tuned element by element,
    skipping entries that can never be used (king value, passed pawns on ranks 0/7,
    attack units of pawns and kings, pawns on ranks 0/7)."""
    slots = []
    for name in bot.TUNED_WEIGHTS:
        v = getattr(bot, name)
        if name.startswith("PST_"):
            for p in range(1, 7):
                for i in range(len(v[p])):
                    if p == 1 and name.startswith("PST_RANK") and not 1 <= i <= 6:
                        continue
                    slots.append((name, (p, i)))
        elif isinstance(v, list):
            for i in range(len(v)):
                if name.startswith("VALUE") and not 1 <= i <= 5:
                    continue
                if name.startswith("PASSED") and not 1 <= i <= 6:
                    continue
                if name == "ATTACK_UNITS" and not 2 <= i <= 5:
                    continue
                slots.append((name, i))
        else:
            slots.append((name, None))
    return slots


def get_w(bot, slot):
    name, i = slot
    v = getattr(bot, name)
    if i is None:
        return v
    if isinstance(i, tuple):
        return v[i[0]][i[1]]
    return v[i]


def set_w(bot, slot, value):
    name, i = slot
    if i is None:
        setattr(bot, name, value)
    elif isinstance(i, tuple):
        getattr(bot, name)[i[0]][i[1]] = value
    else:
        getattr(bot, name)[i] = value


def slot_label(slot):
    name, i = slot
    if i is None:
        return name
    if isinstance(i, tuple):
        return f"{name}[{PIECE_NAMES[i[0]]}][{i[1]}]"
    return f"{name}[{i}]"


def format_table(name, rows):
    """A per-piece table as a multi-line Python literal (the form bot.py uses)."""
    lines = [f"{name} = ["]
    for p, row in enumerate(rows):
        lines.append(f"    {list(row)},".ljust(48) + f"# {PIECE_NAMES[p]}")
    lines.append("]")
    return "\n".join(lines)


def white_evals(bot, boards):
    """bot.evaluate() for every board, from White's point of view."""
    ev = bot.evaluate
    return np.array([ev(b) if b.turn == chess.WHITE else -ev(b) for b in boards], dtype=np.float64)


def feature_matrix(bot, slots, boards):
    """X[n, i] = feature i of position n (see STEP 1 in the module docstring)."""
    saved = [get_w(bot, s) for s in slots]
    for s in slots:
        set_w(bot, s, 0)
    bot.init_eval()
    base = white_evals(bot, boards)          # all tuned weights 0 -> should be all 0
    assert np.abs(base).max() < 1e-9, "evaluate() has a part that is not a tuned weight"
    X = np.zeros((len(boards), len(slots)))
    t0 = time.time()
    for j, s in enumerate(slots):
        set_w(bot, s, S)
        bot.init_eval()
        X[:, j] = white_evals(bot, boards) / S
        set_w(bot, s, 0)
        if j % 10 == 0:
            print(f"  features {j + 1}/{len(slots)}  ({time.time() - t0:.0f}s)", flush=True)
    for s, v in zip(slots, saved):
        set_w(bot, s, v)
    bot.init_eval()
    return X


def predict(e, K):
    return 1.0 / (1.0 + np.power(10.0, -K * e / 400.0))


def mse(e, y, K):
    return float(np.mean((predict(e, K) - y) ** 2))


def fit_k(e, y):
    """K with the smallest error, by a coarse scan then golden-section refinement."""
    ks = np.linspace(0.1, 3.0, 59)
    k = ks[int(np.argmin([mse(e, y, k) for k in ks]))]
    lo, hi = k - 0.05, k + 0.05
    g = (5 ** 0.5 - 1) / 2
    for _ in range(40):
        a, b = hi - g * (hi - lo), lo + g * (hi - lo)
        if mse(e, y, a) < mse(e, y, b):
            hi = b
        else:
            lo = a
    return (lo + hi) / 2


def tune(Xtr, ytr, Xva, yva, w0, K, iters, lr, l2):
    """Adam gradient descent on  mean((sigmoid(K * X @ w) - y)^2) + l2 * mean((w - w0)^2).
    The small l2 term keeps weights that the data hardly sees (rare features) near
    their hand-set values instead of letting them drift on noise."""
    w = w0.copy()
    m = np.zeros_like(w)
    v = np.zeros_like(w)
    b1, b2, eps = 0.9, 0.999, 1e-8
    c = K * np.log(10) / 400.0
    best = (mse(Xva @ w, yva, K), w.copy(), 0)
    for t in range(1, iters + 1):
        p = predict(Xtr @ w, K)
        # d/dw of mean((p - y)^2) = mean(2 (p - y) * p (1 - p) * c * x)
        g = Xtr.T @ (2 * (p - ytr) * p * (1 - p) * c) / len(ytr) + 2 * l2 * (w - w0) / len(w)
        m = b1 * m + (1 - b1) * g
        v = b2 * v + (1 - b2) * g * g
        w -= lr * (m / (1 - b1 ** t)) / (np.sqrt(v / (1 - b2 ** t)) + eps)
        if t % 100 == 0 or t == iters:
            va = mse(Xva @ w, yva, K)
            tr = float(np.mean((p - ytr) ** 2))
            print(f"  iter {t:5}: train {tr:.6f}  held-out {va:.6f}", flush=True)
            if va < best[0]:
                best = (va, w.copy(), t)
    print(f"  best held-out error at iter {best[2]}")
    return best[1]


def write_back(path, bot, slots, w):
    """Replace the weight lines in bot.py ('NAME = number' or 'NAME = [list]')."""
    text = Path(path).read_text()
    values = {}
    for s, x in zip(slots, w):
        name, i = s
        if i is None:
            values[name] = int(round(x))
        elif isinstance(i, tuple):
            values.setdefault(name, [list(r) for r in getattr(bot, name)])[i[0]][i[1]] = int(round(x))
        else:
            values.setdefault(name, list(getattr(bot, name)))[i] = int(round(x))
    for name, val in values.items():
        if name.startswith("PST_"):
            pat = re.compile(rf"^{name} = \[\n.*?^\]", re.M | re.S)
            new = format_table(name, val)
        else:
            pat = re.compile(rf"^{name} = (\[[^\]]*\]|-?\d+)", re.M)
            new = f"{name} = {val}"
        assert len(pat.findall(text)) == 1, name
        text = pat.sub(lambda _: new, text)
    Path(path).write_text(text)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=str(ROOT / "tools" / "data" / "selfplay.txt"))
    ap.add_argument("--bot", default=str(BOT))
    ap.add_argument("--iters", type=int, default=3000)
    ap.add_argument("--lr", type=float, default=1.0, help="Adam step, centipawns")
    ap.add_argument("--l2", type=float, default=1e-4)
    ap.add_argument("--max", type=int, default=0, help="use at most this many positions (0 = all)")
    ap.add_argument("--write", action="store_true", help="write the tuned weights into --bot")
    ap.add_argument("--cache", help="save / reuse the feature matrix in this .npy file (same data and bot layout)")
    args = ap.parse_args()

    # Load positions (duplicates removed), shuffle, hold out 10%.
    seen = {}
    for line in Path(args.data).read_text().splitlines():
        fen, res = line.rsplit(";", 1)
        seen.setdefault(fen, float(res))
    items = list(seen.items())
    random.Random(42).shuffle(items)
    if args.max:
        items = items[:args.max]
    y = np.array([r for _, r in items])
    boards = [chess.Board(f, chess960=True) for f, _ in items]
    print(f"{len(boards)} unique positions; White wins {np.mean(y == 1):.1%}, draws {np.mean(y == 0.5):.1%}, "
          f"Black wins {np.mean(y == 0):.1%}")

    bot = load_bot(args.bot)
    bot.MOPUP_ON[0] = True
    slots = weight_slots(bot)
    print(f"{len(slots)} weights to tune")
    if args.cache and Path(args.cache).exists():
        X = np.load(args.cache)
        assert X.shape == (len(boards), len(slots)), "cache does not match: delete it"
    else:
        X = feature_matrix(bot, slots, boards)
        if args.cache:
            np.save(args.cache, X)
    w0 = np.array([get_w(bot, s) for s in slots], dtype=np.float64)
    e0 = white_evals(bot, boards)
    print(f"check: features @ weights vs evaluate(): max diff {np.abs(X @ w0 - e0).max():.2f} cp")

    n_va = len(y) // 10
    Xva, yva, Xtr, ytr = X[:n_va], y[:n_va], X[n_va:], y[n_va:]
    K = fit_k(Xtr @ w0, ytr)
    print(f"K = {K:.4f}; error before tuning: train {mse(Xtr @ w0, ytr, K):.6f}, "
          f"held-out {mse(Xva @ w0, yva, K):.6f}")

    w = tune(Xtr, ytr, Xva, yva, w0, K, args.iters, args.lr, args.l2)
    wr = np.round(w)
    print(f"after tuning (rounded): train {mse(Xtr @ wr, ytr, K):.6f}, held-out {mse(Xva @ wr, yva, K):.6f}")

    print("\nweight                          old      new")
    for s, a, b in zip(slots, w0, wr):
        print(f"  {slot_label(s):28} {a:7.0f}  {b:7.0f}")
    out = Path(args.data).with_suffix(".tuned.json")
    out.write_text(json.dumps({"K": K, "weights": {slot_label(s): float(x) for s, x in zip(slots, w)}},
                              indent=1))
    if args.write:
        write_back(args.bot, bot, slots, wr)
        print(f"written into {args.bot}")


if __name__ == "__main__":
    main()
