# Chessbot League 2026 — Plan

**Deadline: Fri 11 Dec 2026, 23:59 IST. One submission, it can't be edited afterwards. Submit on the morning of the 11th.**

## Strategy
1. Round 1 points come from house levels 5–7 (a level-7 win is worth 6 points, a level-2 win 1). Strength is what qualifies.
2. Never lose by accident: keep a hard time stop at about 70% of the limit, always have a best move so far, and catch every exception.
3. Prove every change: play a new version against the previous one in `versions/` over 50+ games. Keep it only if it scores better.
4. Never hard-code chess rules. Game endings go through python-chess (`outcome()`, `is_variant_end()`), so the finals rule change only needs evaluation tweaks.
5. Write our own code (similarity check) and understand every line (viva).

## Schedule
| Day | Version | Work | Done when |
|---|---|---|---|
| Sun 6 | **v1** ✅ | Iterative deepening, alpha-beta, quiescence, MVV-LVA + killers, tapered piece-square tables, safe timing | Beats level 2 12–0 ✅, passes validate ✅ |
| Mon 7 | v2 | Transposition table (Zobrist key), TT move first, history heuristic, check extension, profile and speed up evaluation and ordering | v2 > v1 over 50+ games |
| Tue 8 | v3 | Evaluation: pawn structure (doubled, isolated, passed), king safety (pawn shield, attackers), mobility (cheap), rooks on open files, tune PSTs | v3 > v2; test vs Stockfish 1320/1500 on the Mac |
| Wed 9 | v4 | PVS, null-move pruning, late move reductions, aspiration windows, delta pruning in quiescence | v4 > v3 at 0.25 s and 0.5 s |
| Thu 10 | freeze | Hundreds of games, a slow-machine test (`--time 0.15`), memory check, all variants, README. **Code freeze** | 0 timeouts or crashes, validate passes |
| Fri 11 | submit | Final validate, read through the code, submit | ✅ |
| 13–14 | finals | If we make the top 8: adapt the evaluation to the new rule within 24 h | |

## Testing commands
```bash
python tools/match.py --a my_bot --b versions/v1.py --pairs 25        # new vs old (50 games)
python tools/match.py --a my_bot --b level2 --pairs 10
python tools/match.py --a my_bot --b stockfish1500 --pairs 5          # needs `brew install stockfish`
python tools/match.py --a my_bot --b level2 --pairs 3 --variant atomic
python tools/match.py --a my_bot --b level2 --pairs 5 --time 0.15     # simulate a slower arena PC
python play_local.py --vs human                                       # play it yourself
python make_submission.py                                             # build + validate the zip
```

## Results log
| Date | Version | Opponent | Games | Score | Notes |
|---|---|---|---|---|---|
| 6 Dec | v1 | level2 | 12 | 12–0 | avg 0.14 s/move, max 0.175 s |
| 6 Dec | v1 | level2 (6 variants) | 24 | 21–3 | no crashes; antichess loses (expected, evaluation is backwards there) |
| 6 Dec | v1 | random / greedy / level2 | 12 each | 12–0 each | |
| 6 Dec | v1 | Stockfish skill 0 | 12 | 10–2 (83%) | 0.25 s |
| 6 Dec | v1 | Stockfish 1320 | 12 | +10 =1 -1 (88%) | 0.25 s |
| 6 Dec | v1 | Stockfish 1500 (≈ house level 3) | 12 | +7 =1 -4 (63%) | 0.25 s |
| 6 Dec | v1 | Stockfish 2100 | 8 | +3 -5 (38%) | 0.25 s — the current ceiling |
| 6 Dec | v1 | Stockfish 1500 | 8 / 6 | 50% at 0.5 s, 83% at 1.0 s | small samples |
| 6 Dec | v1 | level2, 0.12 s (slow-PC sim) | 8 | 8–0 | 0 timeouts at any time limit |

Notes: v1 only uses ~0.14 s of the 0.25 s limit (max 0.176 s). There's room to think longer safely (v2).

