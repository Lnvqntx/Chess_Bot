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
| Tue 8 | **v3** ✅ | Evaluation: pawn structure (doubled, isolated, passed), king safety (pawn shield, attackers), mobility (cheap), rooks on open files, tune PSTs | v3 > v2; test vs Stockfish 1320/1500 on the Mac |
| Wed 9 | **v4** ✅ | PVS, null-move pruning, late move reductions, aspiration windows, delta pruning in quiescence | v4 > v3 at 0.25 s and 0.5 s ✅ |
| Tue 8 | **v5** ✅ | Mop-up + draw contempt, Texel tuning (tried, dropped), more think time | v5 > v4 at 0.25 s and 0.5 s ✅ |
| Thu 10 | freeze | Hundreds of games, a slow-machine test (`--time 0.15`), memory check, all variants, README. **Code freeze** | 0 timeouts or crashes, validate passes |
| Wed 9 | **v6b** (experimental branch) | Own bitboard board + Chess960 move generator under the v5 search (standard rules only), v5 as fallback | perft = python-chess, > 55% vs v5 at 0.25 s, not worse at 0.5 s |
| Wed 9 | **v7** (hardening) | No new features: hard stop 80% -> 75%; long timing runs, variants, edge cases, memory | 0 timeouts by the bot, max think < 80% at every limit |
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
python tools/bench.py versions/v2.py my_bot --depth 4                  # evals/s and nodes/s on fixed positions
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
| 6 Dec | v3 step 1: pawn structure (passed by rank, doubled, isolated; pawn cache) | v2 | 50 | +24 =12 -14 (60%) | kept; −2.5% nodes/s |
| 6 Dec | v3 step 2: + king safety (pawn shield, attackers on king zone; middlegame only) | step 1 | 50 | +26 =11 -13 (63%) | kept; −16% nodes/s |
| 6 Dec | v3 step 3: + rooks on open / half-open files (7th rank already in PSTs) | step 2 | 50 | +21 =11 -18 (53%) | kept (just over the 52% bar); −4% nodes/s; one move at 0.224 s |
| 6 Dec | v3 step 4: + mobility (N, B, R, Q; attacks shared with king safety) | step 3 | 50 | +20 =7 -23 (47%) | **dropped**; −14% nodes/s; 1 timeout (0.30 s, 2 games in parallel; not reproduced in 500 moves in-process) |
| 6 Dec | v3 step 5: time budget, hard stop 75% (was 70%), start next depth at 0.4 (was 0.5) | step 3 | 50 | +27 =9 -14 (63%) | kept; avg 0.146 s/move, max 0.194 s; level2 at 0.12 s 10–0, max 0.071 s |
| 6 Dec | **v3** (steps 1+2+3+5) | v2 | 50 | +27 =12 -11 (66%) | 0.25 s, avg 0.144 s/move, max 0.200 s, 0 timeouts |
| 6 Dec | v3 / v2 (seed 808) | Stockfish 1500 | 12 each | v3 +5 =2 -5 (50%), v2 +10 =1 -1 (88%) | 1 game at a time; small sample, see next row |
| 6 Dec | v3 / v2 (seed 4242) | Stockfish 1500 | 24 each | v3 +21 =0 -3 (88%), v2 +13 =3 -8 (60%) | 1 game at a time; over 36 games: v3 75%, v2 69% |
| 6 Dec | v3 / v2 (seed 808) | Stockfish 2100 | 12 each | v3 +5 =0 -7 (42%), v2 +3 =0 -9 (25%) | 1 game at a time |
| 6 Dec | v3 | level2, 0.12 s (slow-PC sim) | 10 | 10–0 | max 0.063 s, 0 timeouts |
| 6 Dec | v3 | v2 at 0.5 s / 1.0 s | 10 each | +4 =2 -4 (50%) / +4 =3 -3 (55%) | max 0.383 s / 0.762 s, 0 timeouts; small samples |
| 6 Dec | v3 | level2 in threecheck / atomic / kingofthehill / crazyhouse | 4 each | 4–0 each | no crashes |
| 6 Dec | v3 | memory, self-play at 1.0 s in one process | 2 games | peak RSS 116 MB | TT reached its cap once; pawn cache < 20k entries |
| 6 Dec | v4 step 1: PVS (principal variation search) | v3 | 50 + 50 | +15 =12 -23 (42%), +20 =7 -23 (47%) | **dropped**; same scores as alpha-beta at fixed depth, −16% nodes at depth 4, avg depth 2.92 → 3.10 |
| 6 Dec | v4 step 2: null-move pruning (R 2/3; not in check, not with pawns only, not twice in a row, known rules only) | v3 | 50 | +23 =5 -22 (51%) | **dropped** (below the 52% bar); −24% nodes at depth 4, avg depth 3.02 → 3.12 |
| 6 Dec | v4 step 3: LMR from depth 3, reduce 1-2 plies | v3 | 50 | +15 =8 -27 (38%) | **dropped**; −15% nodes at depth 4 |
| 6 Dec | v4 step 3b: LMR from depth 4, reduce 1 ply | v3 | 50 | +24 =10 -16 (58%) | kept; note: does not act in a 4-ply search (same node count as v3), so most of the edge is noise at 0.25 s; acts at depth 5+ |
| 6 Dec | v4 step 4: + aspiration windows from depth 4 (±40, ×3 on fail) | step 3b | 50 | +19 =9 -22 (47%) | **dropped** |
| 6 Dec | v4 step 5: + futility pruning (depth 1-2, margins 150 / 300) and delta pruning in quiescence (margin 200), standard rules only | step 3b | 50 | +26 =9 -15 (61%) | kept; −42% nodes at depth 4, avg depth 3.00 → 3.25 |
| 6 Dec | v4 step 6: + check extension (cap ply < 2·depth) | step 5 | 50 | +26 =9 -15 (61%) | kept; +17% nodes at depth 4 |
| 6 Dec | **v4** (steps 3b + 5 + 6) | v3 | 50 | +22 =11 -17 (55%) | 0.25 s, avg 0.146 s/move, max 0.202 s, 0 timeouts |
| 6 Dec | **v4** | v3 at 0.5 s | 40 | +20 =10 -10 (62.5%) | avg 0.288 s, max 0.390 s, 0 timeouts |
| 6 Dec | v4 / v3 (seed 929) | Stockfish 1500 | 24 each | v4 +15 =2 -7 (67%), v3 +13 =2 -9 (58%) | 1 game at a time |
| 6 Dec | v4 / v3 (seed 929) | Stockfish 2100 | 24 each | v4 +6 =4 -14 (33%), v3 +2 =2 -20 (12.5%) | 1 game at a time |
| 6 Dec | v4 | level2, 0.12 s (slow-PC sim) | 10 | 10–0 | max 0.065 s, 0 timeouts |
| 6 Dec | v4 | level2 in threecheck / atomic / kingofthehill / crazyhouse / antichess | 4 each | 4–0 ×4, antichess 3–1 | no crashes |
| 6 Dec | v4 | memory, self-play at 1.0 s in one process | 2 games | peak RSS 119 MB | max move 0.754 s; make_submission.py PASSED |

| 9 Dec | v4 strength ladder (seed 1209, 0.25 s) | Stockfish 1500 / 1800 / 2100 / 2400 | 20 each | 75% / 47.5% / 40% / 17.5% | roughly level with SF ~1800-2000 at this time control; 0 timeouts, max 0.197 s |
| 8 Dec | v5 | level2, 0.12 s (slow-PC sim) | 10 | 10–0 | max 0.077 s, 0 timeouts |
| 8 Dec | **v5** (steps 1 + 3; hand-set weights) | v4 (seed 1208) | 200 | +88 =39 -73 (53.8%) | 0.25 s; avg 0.176 s, max 0.216 s, 0 timeouts in 200 games |
| 8 Dec | **v5** | v4 at 0.5 s (seed 1209) | 40 | +20 =9 -11 (61.3%) | avg 0.348 s, max 0.409 s, 0 timeouts |
| 8 Dec | v5 / v4 ladder (seed 1209, 2 games at a time) | Stockfish 1500 / 1800 / 2100 / 2400 | 20 each | v5 57.5% / 30% / 22.5% / 12.5%; v4 65% / 55% / 20% / 22.5% | 0 timeouts |
| 8 Dec | v5 / v4 ladder (seed 1210) | Stockfish 1500 / 1800 | 20 each | v5 77.5% / 27.5%; v4 32.5% / 32.5% | over all 120 ladder games both score 37.9%: the ladder can't separate them at 20 games per level |
| 8 Dec | v5 | level2 in threecheck / atomic / kingofthehill / crazyhouse / antichess | 4 each | 4–0 ×4, antichess 0–4 (seeds 78/79: 6–2, 5–3, the same as v4) | no crashes or timeouts |
| 8 Dec | v5 | memory, self-play at 1.0 s in one process | 2 games | peak RSS 137 MB | max move 0.803 s; make_submission.py PASSED |
| 9 Dec | v6b correctness: perft | python-chess | 2 x 2,000 positions | PASSED both | seeds 1 and 9 (the second on the final code); move lists 2 plies deep, keys / scores / castling / en passant after every move, evaluation = v5, perft(3) on all, perft(4) on 200 (+24 hand-made edge cases); 344 with castling, 144 en passant, 124 unusable en-passant square, 410 promotions, 458 in check |
| 9 Dec | v6b fixed-depth search | v5, 40 bench positions, depth 4 | 40 | same move 40/40, score 40/40, nodes 36/40 | with ties broken the same way; the 4 others are TT hash collisions in **v5** (Python `hash()` maps f8/g8/h8 onto a1/b1/c1), shown by tools/v5_collisions.py |
| 9 Dec | v6b speed | v5 (tools/bench.py) | 40 positions | 22.5k -> 41.9k nodes/s (x1.86) | evaluation 68k -> 135k/s; average depth reached by get_move: 0.25 s 2.88 -> 3.40, 0.5 s 3.45 -> 3.65 |
| 9 Dec | v6b (first run; code changed during the match) | v5 (seed 1210) | 100 | +65 =16 -19 (73.0%) | 0.25 s; avg 0.176 s, max 0.263 s (4 cores overloaded by other tests) |
| 9 Dec | **v6b** | v5 (seed 4711) | 100 | +55 =17 -28 (63.5%) | 0.25 s; avg 0.177 s, max 0.226 s; 3 **v5** timeouts in games 1-5 while a benchmark was still running (62.4% without them) |
| 9 Dec | **v6b** | v5 at 0.5 s (seed 5150) | 40 | +26 =4 -10 (70.0%) | avg 0.346 s, max 0.426 s, 0 timeouts |
| 9 Dec | v6b hunt | level2 / v5 | 190 / 147 | +190 / +100 =18 -29 (74%) | 0.25 s, referee; 0 illegal moves, crashes or timeouts by v6b (1 v5 timeout); max 0.215 s |
| 9 Dec | v6b hunt, in-process | random / v5 | 150 / 80 | 7,110 moves checked | 0.03-0.15 s; 0 illegal moves, 0 fallbacks to v5 |
| 9 Dec | v6b | level2 in threecheck / atomic / kingofthehill / crazyhouse / antichess | 4 each | 4-0 x4, antichess 2-2 | all go to the v5 engine (checked in-process); no crashes or timeouts |
| 9 Dec | v6b | memory, self-play at 1.0 s in one process | 2 games | peak RSS 151 MB | all caches filled to their caps at once: 156 MB |
| 9 Dec | v6b | level2, 0.15 s (slow-PC sim) | 10 | 10-0 | max 0.109 s, 0 timeouts; make_submission.py PASSED (bot.py 95 KB) |
| 9 Dec | v7 depth (75% vs v6b's 80%) | v6b, 40 bench positions x 3 reps | 120 each | avg depth 0.25 s 3.36 -> 3.37, 0.5 s 3.82 -> 3.71, 1.0 s 4.43 -> 4.38 | the depth cost of the extra margin is within run-to-run noise at 0.25 s |
| 9 Dec | **v7** run 1 | v5 (seed 7001) | 300 | +177 =48 -75 (67.0%) | 0.25 s, 2 workers; **2 v7 timeouts** (pos 859, 611; process killed at 0.30 s, so no time logged); 3 moves > 0.22 s: 0.235, 0.224, 0.247 s; p99.9 0.205 s; 0 fallbacks, 0 illegal |
| 9 Dec | **v7** | level2 (seed 7002) | 200 | 200-0 | 0.25 s; 0 timeouts, max 0.223 s (1 move > 0.22 s; 0.197 s inside get_move), 0 fallbacks |
| 9 Dec | **v7** run 2 (instrumented) | v5 (seed 7001) | 300 | +185 =53 -62 (70.5%) | 0.25 s; **1 v7 timeout** (pos 62): get_move **returned in 0.176 s**, the answer reached the referee after > 0.30 s; 2 moves > 0.22 s: 0.224, 0.231 s; 0 fallbacks |
| 9 Dec | **v7** run 3 (instrumented, referee timestamps) | v5 (seed 7003) | 300 | +190 =36 -74 (69.3%) | 0.25 s; **0 timeouts**, 0 moves > 0.22 s, max 0.215 s (0.212 s inside get_move); harness overhead before get_move p50 1.6 / max 23 ms, after p50 0.6 / max 10 ms; 0 fallbacks |
| 9 Dec | **v7** | v5 at 0.5 s (seed 7005) | 40 | +20 =8 -12 (60.0%) | 0 timeouts, avg 0.327 s, **max 0.3997 s** (79.9%; 24 ms over the 0.375 s budget inside get_move), next 0.387 s; 0 fallbacks |
| 9 Dec | **v7** | v5 at 1.0 s (seed 7005) | 40 | +25 =10 -5 (75.0%) | 0 timeouts, avg 0.635 s, max 0.784 s; 0 fallbacks |
| 9 Dec | v7 | level2 in threecheck / atomic / kingofthehill / crazyhouse / antichess | 4 each | 4-0 x4, antichess 3-1 | every move by the v5 engine (logged per move); no crashes or timeouts, max 0.195 s |
| 9 Dec | v7 | v5 in horde, in-process (fixed setup: the referee cannot play it) | 4 | 2-2 (Black won all 4) | 290 moves, all by the v5 engine, max 0.195 s |
| 9 Dec | v7 edge cases | in-process | 80 calls | 0 failures | 1 legal move, 3 mates in 1 (all found), 3 KQK/KRK stalemate traps (none stalemated), half-move clock 99 (incl. mate on move 100), 6 real 199-ply move stacks, FEN boards with empty stack (960 castling, en passant, check, promotion), limits 0.03-1.0 s; worst 0.023 s at 0.05 s |
| 9 Dec | v7 | memory, self-play at 1.0 s in one process | 2 games (167 + 61 plies) | peak RSS 148 MB | FAST_TT 386k of 400k; max think 0.767 s; make_submission.py PASSED (bot.py 95,199 B, 33 MB in its check) |
Notes: v1 only uses ~0.14 s of the 0.25 s limit (max 0.176 s). There's room to think longer safely (v2).


Notes on v2:
- Stockfish results from the Mac (v1 rows above) and from the Linux test box are not comparable; compare v1 and v2 on the same machine and seed.
- A garbage-collection pause of up to 0.2 s was found (TT entries held Move objects). Fixed by storing moves as ints and calling `gc.freeze()` after each move; pauses are now < 30 ms.
- Max think times above 0.2 s only appeared with 3 parallel games plus Stockfish on 4 cores (the referee's own threads were delayed). With 1 game at a time: max 0.176 s.
- Check extension did not help at our depth (3–4 ply). Maybe retry in v4 together with null-move pruning / LMR, which free up depth.

Notes on v3:
- Speed (tools/bench.py, 40 fixed positions, depth 4): evaluate() 272k → 103k calls/s, search 57k → 43k nodes/s (−24%). The better evaluation more than pays for it.
- Steps were tested 1 match at a time with 2 games in parallel; Stockfish matches 1 game at a time. All on Python 3.11 (arena version).
- The edge over v2 at 0.5 s and 1.0 s looked smaller (50%, 55% over 10 games). Worth a bigger sample on Thursday.
- Mobility may be worth retrying once v4's pruning gives more depth, or in a cheaper form (knights and bishops only).

Notes on v4:
- Speed (tools/bench.py, 40 fixed positions): nodes for a 4-ply search −31% vs v3, for a 5-ply search −45%. Nodes/s about the same (±10% run-to-run noise on this box). Average depth reached by get_move: 0.25 s 2.92 → 3.12, 0.5 s 3.42 → 3.55.
- At 0.25 s we only reach 3-4 plies, so techniques that pay off deeper (PVS, null move, aspiration) gained too little and were dropped; the bigger edge at 0.5 s (62.5%) suggests the finals' 1 s will favour v4 more. Null move (51%) and PVS could be retried at 1 s.
- Futility and delta pruning only run under standard rules (`PRUNING_VARIANTS`); under any other rule set, including the finals' new rule, they switch off automatically. Re-enable them only after checking the new rule.
- 50-game matches have about ±7% noise (one sigma): step 3b's 58% came from a change that barely acts at 0.25 s.

Notes on v5:
- Mop-up is neutral in full games (50% vs v4) but wins clearly in won endgames (`tools/convert.py`: 9/12 converted vs v4's 5/12). Kept for that reason. Only on under standard rules, like the pruning (`MOPUP_ON`).
- Texel tuning (`tools/selfplay.py`, `tools/tune.py`, log in `tools/texel_result.log`): 220,789 quiet positions from 3,293 self-play games, 204 weights. Held-out error fell only 0.1293 -> 0.1290, weights moved a few cp, and the tuned bot scored 53.5% then 47.5% vs v4. Not kept. Our hand-set weights already fit our own games about as well as this data can show. Ideas if we retry: many more games with fewer positions each (results of one game are strongly correlated), or labels from deeper searches.
- The weights refactor itself changes nothing: evaluate() is identical to v4 on 22,496 random positions (mop-up off).
- Time: the biggest gain of v5 (59% vs step 1). Max think stayed <= 0.216 s at 0.25 s over 300+ games, under the 0.23 s target. On a slower arena PC the 80% hard stop still leaves 50 ms + the 50 ms tolerance.
- Stockfish ladders at 20 games per level are too noisy to compare versions: the same version swung from 32.5% to 77.5% vs SF 1500 between two seeds. Use head-to-head matches of 100+ games.

Notes on v6b (experimental, branch only until accepted):
- What it is: our own board (bitboards, moves as ints, make/unmake, incremental Zobrist key and material/PST score) and our own Chess960 move generator, under a line-for-line port of the v5 search and evaluation. Used only for a plain `chess.Board` under standard rules; every other board class (variants, the finals' rule change) uses v5. Any illegal move or exception hands over to v5 (tested by forcing both).
- Changes beyond the port: the TT move is tried before the other moves are generated; quiescence sorts captures with a capture-only key; evaluations cached by Zobrist key; the cycle garbage collector is paused during the search (+15%); insufficient material is a draw in the search, and mate on the 100th half-move beats the 50-move rule (both as python-chess rules them; v5 had neither).
- v5 bug found on the way: v5's TT key is Python's `hash()` of python-chess's transposition key. Python hashes ints modulo 2^61-1, so a piece on f8/g8/h8 gives the same hash as on a1/b1/c1 and two different positions can share a TT entry. Rare, but real (5 to 7 wrong TT hits in some 4-ply searches). Zobrist keys fix it.
- Tried and dropped: inlining the node counter and the evaluation-cache lookup (1-3%, within noise).
- Tools: `tools/perft_check.py` (perft + state checks vs python-chess), `tools/equiv_check.py` (fixed-depth search vs v5), `tools/stress.py` (in-process illegal-move / fallback hunt, memory), `tools/v5_collisions.py`.

Independent check of v6b (9 Dec, separate 2-core box, Python 3.13):
| Check | Result |
|---|---|
| Own move generator vs python-chess, 250 random games biased to captures/promotions/castling/checks, fresh + incremental positions, incl. chess960=False | 55,732 positions, **0 mismatches** |
| v6b vs v5, 0.25 s, 30 pairs (seed 4141) | +29 =13 -18 (**59.2%**), 0 timeouts; max 0.287 s while another CPU-heavy job ran on the box |
| v6b vs level2, 0.25 s, 15 pairs, 1 game at a time, nothing else running | 30-0, avg 0.165 s, **max 0.204 s** |
| v6b vs Stockfish 2300, 0.25 s, 15 pairs (seed 2300) | +3 =6 -21 (20%); v5 on the same seed: 15% |
| make_submission.py | PASSED (bot.py 94,963 B of 102,400 B) |

Notes on v7 (hardening, 9 Dec; no new features):
- Only change: TIME_HARD 0.80 -> 0.75 (hard stop 0.1875 s at 0.25 s, 0.375 s at 0.5 s, 0.75 s at 1.0 s). Search, evaluation and move generator are identical to v6b.
- Timeouts at 0.25 s: 3 in 900 games vs v5 (52k of our moves), 0 in 200 vs level2. They are not in the bot: in the one we could time, get_move returned after 0.176 s and the answer still reached the referee after 0.30 s. With referee-side timestamps (run 3), the time outside get_move is normally < 25 ms, so a > 125 ms gap is an outside stall. This VM shows CPU steal time, and a 5 ms sleep loop running alongside woke ~50 ms late at multiples of 600 s. Memory pressure was 0 the whole time (16 GB free). On a quiet arena PC this should not happen; the bot cannot guard against it except by thinking less.
- Inside get_move the worst overshoot past the budget was 46 ms (run 1), 24 ms at 0.5 s, else < 25 ms. Every node checks the clock every 64 nodes, so the likely source is a dict resize that cannot be interrupted: FAST_TT growing past 349,525 entries costs 7-25 ms once per fill (measured), EVAL_CACHE past 174,762 about 4 ms. Capping FAST_TT at ~340k would avoid the biggest resize; not done at freeze, as it is within the 112 ms of slack and the tables fit in memory.
- Test harness used (scratch, not in the repo): a wrapper bot that logs each get_move's entry / exit time, engine and any fallback, and a copy of tools/match.py that logs referee send / receive times and lists every think time above 88% of the limit.

## v8 (12 Dec, FINAL) - table caps below Python's dict-resize points
TT_MAX_ENTRIES / FAST_TT_MAX 400k -> 300k, EVAL_CACHE_MAX 200k -> 170k, so the 7-25 ms dict resize found in
the v7 hardening can't happen mid-search. Nothing else changed.
| Check | Result |
|---|---|
| v8 vs v7, 0.25 s, 20 pairs (seed 1212) | +18 =7 -15 (53.8%, equal strength), avg 0.164 s, max 0.195 s, 0 timeouts |
| In-process smoke test, 6 games x 60 moves | 0 illegal moves, max 0.189 s |

## SUBMITTED: Sat 12 Dec 2026, 20:04 IST
`Abomasnow.zip` = v8 (`my_bot/bot.py` = `versions/v8.py`) + `my_bot/README.md`. Team Abomasnow, solo (Lochan).
Validator PASSED. Submitted code = commit 59f2d5d + README update. Next: Round 1 results; if we make the top 8, see FINALS.md.

## Final result (published 22 Dec 2026)
Round 1 (Qualifier, 24 games vs house levels 2-7 at 0.25 s): **rank 115 / 136, 17 / 84 points (8 W, 2 D, 14 L)**.
Did not qualify for Round 2 (top 16; cut-off was 43 points). Per-game logs were not published, so the gap
between local testing and the arena result is not explained. See "Lessons learned" in the main README.

