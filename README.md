# Abomasnow: a Chess960 bot in pure Python

My entry for the **Chessbot League 2026** (Winter of Quants, Quant Club, IIT Bombay): a chess bot that plays **Chess960 (Fischer Random)** in **pure Python**, with **0.25 s per move on 1 CPU core and 256 MB of RAM**, and no engines, opening books, tablebases or neural nets.

It was built solo in about a week, starting from zero knowledge of chess programming, through eight tested versions (v1 → v8).

- **Final bot:** [`my_bot/bot.py`](my_bot/bot.py) (one file, ~95 KB), explained in [`my_bot/README.md`](my_bot/README.md)
- **Every version:** [`versions/`](versions)
- **Development and test log:** [`docs/DEV_LOG.md`](docs/DEV_LOG.md)
- **Competition rules:** [`problem_statement.pdf`](problem_statement.pdf)

---

## Result

| Round | Format | Result |
|---|---|---|
| **Round 1 (Qualifier)** | 24 games vs six house-bot levels at 0.25 s/move, max 84 pts, top 16 advance | **Rank 115 / 136**, 17 pts (8 W, 2 D, 14 L). Did not qualify |

**An honest note.** The bot looked much stronger in local testing than it did in the arena. With the official referee from the starter kit, it beat house level 2 in 200 of 200 games and scored up to 40% against Stockfish limited to 2100 Elo. But Round 1 has many more wins than our 8, even among teams well below the top 16. Per-game logs weren't published, so the cause is unknown. The likely suspects are arena conditions (hardware speed, timing overhead, Python version) that the local setup didn't reproduce, and house levels 4–7 being much stronger than the Stockfish settings we calibrated against. See [Lessons learned](#lessons-learned).

---

## How the bot works

`get_move(board, time_limit)` returns one move. Inside it:

**Two engines, one safety net**
- **Fast engine (v6b+).** Our own board: Python-int **bitboards**, an incremental **Zobrist** hash and incremental material/piece-square score, **make/unmake** without copies, and our own pseudo-legal **Chess960 move generator** (castling from any files, en passant, promotions) with a king-safety legality test. It's about 1.9× faster than going through python-chess. We verified it with **perft** against python-chess on 4,000+ positions, plus an independent check on 55,732 positions, with 0 mismatches.
- **Fallback engine (v5).** The same search on python-chess. It's used automatically for any non-standard rules (the finals' surprise rule change), and if the fast engine ever produced a move python-chess didn't accept.

**Search**
- Iterative deepening **negamax with alpha-beta pruning**
- **Transposition table** (depth, score, bound type, best move) that persists between moves
- **Quiescence search** over captures and check evasions
- **Move ordering:** TT move → promotions/captures (MVV-LVA) → killer moves → history heuristic
- **Late move reductions**, **futility pruning**, **delta pruning** and a capped **check extension**
- Tested and dropped because they didn't win at 0.25 s: PVS, null-move pruning, aspiration windows, mobility

**Evaluation** (all numbers our own)
- Material plus **piece-square tables generated from rules** (centralisation, pawn advance, king shelter vs king activity), **tapered** between middlegame and endgame
- **Pawn structure** (passed, doubled and isolated pawns, cached by pawn bitboards), **king safety** (pawn shield, attackers on the king zone), **rooks on open files**, **bishop pair**
- **Mop-up** in won endgames, plus **draw contempt** when clearly ahead

**Time and safety**
- Hard stop at **75% of the time limit**, using the best move from the last finished depth
- The garbage collector is frozen and the tables are capped below Python's dict-resize points to avoid mid-search pauses
- Any exception falls back to a legal move

---

## Development: eight versions, each tested against the last

Every change was kept only if it **won a match against the previous version** (usually 50–200 games, colours swapped on the same Chess960 start). Elo values are estimates from those matches at 0.25 s/move.

| Version | What changed | vs previous |
|---|---|---|
| v1 | Iterative deepening alpha-beta, quiescence, MVV-LVA + killers, tapered rule-generated PSTs, safe timing | baseline; 12–0 vs house level 2 |
| v2 | Transposition table, TT-move ordering, history heuristic, smarter time use, `gc.freeze()` fix | **+85 Elo** |
| v3 | Pawn structure, king safety, rooks on open files, bigger time budget | **+147 Elo** |
| v4 | Late move reductions, futility and delta pruning, capped check extension | **+114 Elo** |
| v5 | Mop-up endgames, draw contempt, time tuning (Texel tuning tried, no gain) | **+35 Elo** |
| v6b | Own bitboard board and move generator (1.86× faster), perft-verified, python-chess fallback | **+64 Elo** |
| v7 | Hardening: 900+ game runs, variants, edge cases, memory; hard stop back to 75% | same strength, safer |
| v8 | Tables capped below dict-resize points (removes a 7–25 ms pause) | same strength, safer; **submitted** |

Local reference points at 0.25 s/move against Stockfish limited by Elo (20–30 games each, so ±10%): v4 scored **75% vs 1500** and **40% vs 2100**; v5 scored 15% and v6b **20% vs 2300** on the same openings.

---

## Testing tools

All of these are in [`tools/`](tools) and are not part of the submission.

| Tool | What it does |
|---|---|
| `match.py` | Bot-vs-bot matches over random Chess960 starts using the **official referee**, colours swapped, Elo estimate, timeout/crash report |
| `perft_check.py` | Compares our move generator with python-chess (move lists and perft node counts) |
| `equiv_check.py` | Checks the fast engine gives the same best move and score as v5 at fixed depth |
| `bench.py` | Positions per second and average depth on 40 fixed positions |
| `stress.py` | Long in-process runs hunting for illegal moves and fallbacks |
| `selfplay.py`, `tune.py` | Self-play data generation and Texel tuning of the evaluation weights |
| `convert.py` | Measures how often won endgames are actually converted |

---

## Repository layout

```
my_bot/          the submitted bot (bot.py + README.md with the full technical write-up)
versions/        every accepted version, v1 ... v8
tools/           our testing, tuning and verification scripts
docs/            DEV_LOG.md (results log), FINALS_PLAYBOOK.md, STARTER_KIT.md
core/            official referee from the starter kit (unchanged)
house_bots/      house bots levels 1-2 from the starter kit
practice/        Stockfish practice opponents (testing only; Stockfish is never used by the bot)
examples/        random and greedy example bots from the starter kit
```

## Run it

```bash
pip install -r requirements.txt              # python-chess 1.11.2, numpy
python play_local.py --vs level2 --show      # watch it play
python play_local.py --vs human              # play against it
python tools/match.py --a my_bot --b versions/v5.py --pairs 10
python make_submission.py                    # official validator
```

Stockfish practice opponents need a `stockfish` binary on your PATH.

---

## Lessons learned

1. **Test like the arena, not like your laptop.** All our testing ran on our own machines against Stockfish settings and house level 2. The secret levels 4–7 and the arena's hardware were never reproduced. Next time I'd build a slow-machine profile (CPU-limited container, exact Python version, the referee's real overhead) early and test against it constantly.
2. **Calibrate against the real opponents early.** Strength against Stockfish limited to N Elo at 0.25 s doesn't map cleanly onto other bots. Asking the organisers for sample games or logs, and comparing notes with other teams, would have shown the gap sooner.
3. **Measure, don't guess.** Every version was tested against the one before, which caught real bugs: garbage-collector pauses, a dict-resize stall, and a check extension that looked good but lost.
4. **Correctness checks make risky speed-ups possible.** Writing our own move generator was only safe because perft comparison against python-chess can prove it correct.

## Credits

- Starter kit, official referee (`core/`), house bots, validator and problem statement: **Quant Club, IIT Bombay**, Chessbot League 2026.
- [python-chess](https://github.com/niklasf/python-chess) for rules and legality, and [Stockfish](https://stockfishchess.org/) as a practice opponent only.
- Built with AI assistance (Claude), which the competition allowed. Every design decision and test result is documented in this repo.
