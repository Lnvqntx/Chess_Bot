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
| Mon 7 | **v2** ✅ | Transposition table (Zobrist key), TT move first, history heuristic, check extension, profile and speed up evaluation and ordering | v2 > v1 over 50+ games |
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
| 6 Dec | v2 step 1: transposition table | v1 | 50 | +28 =13 -9 (69%) | kept |
| 6 Dec | v2 step 2: + TT move first, MVV-LVA, killers, history | step 1 | 50 | +26 =8 -16 (60%) | kept |
| 6 Dec | v2 step 3: + check extension (cap ply < 2·depth) | step 2 | 50 | +19 =8 -23 (46%) | **dropped** |
| 6 Dec | v2 step 3b: check extension (cap ply < depth) | step 2 | 50 | +21 =6 -23 (48%) | **dropped** |
| 6 Dec | v2 step 4: + time management (predict next depth, use unfinished depth) | step 2 | 50 | +31 =4 -15 (66%) | kept |
| 6 Dec | v2 step 5: + speed-ups (blended eval tables, fast ordering, hash repetition), TT moves as ints | step 4 | 50 | +26 =7 -17 (59%) | kept; same moves at fixed depth, 21% more nodes/s |
| 6 Dec | **v2** | v1 | 50 | +32 =9 -9 (73%) | 0.25 s, avg 0.125 s/move, max 0.178 s |
| 6 Dec | v2 / v1 (same seed, this Linux box) | Stockfish 1500 | 12 each | v2 +7 =0 -5 (58%), v1 +3 -9 (25%) | 0.25 s; v2 75% with 1 game at a time |
| 6 Dec | v2 / v1 (same seed, this Linux box) | Stockfish 2100 | 12 each | v2 +2 =2 -8 (25%), v1 +1 -11 (8%) | 0.25 s |
| 6 Dec | v2 | level2, 0.12 s (slow-PC sim) | 10 | 10–0 | max 0.048 s, 0 timeouts |
| 6 Dec | v2 | v1 at 0.5 s | 10 | +8 -2 (80%) | max 0.361 s, 0 timeouts |
| 6 Dec | v2 | level2 in threecheck / atomic / kingofthehill / crazyhouse | 4 each | 4–0 each | no crashes |
| 6 Dec | v2 | memory, self-play at 1.0 s in one process | 2 games | peak RSS 133 MB | TT reached its 400k-entry cap |

Notes: v1 only uses ~0.14 s of the 0.25 s limit (max 0.176 s). There's room to think longer safely (v2).


Notes on v2:
- Stockfish results from the Mac (v1 rows above) and from the Linux test box are not comparable; compare v1 and v2 on the same machine and seed.
- A garbage-collection pause of up to 0.2 s was found (TT entries held Move objects). Fixed by storing moves as ints and calling `gc.freeze()` after each move; pauses are now < 30 ms.
- Max think times above 0.2 s only appeared with 3 parallel games plus Stockfish on 4 cores (the referee's own threads were delayed). With 1 game at a time: max 0.176 s.
- Check extension did not help at our depth (3–4 ply). Maybe retry in v4 together with null-move pruning / LMR, which free up depth.
