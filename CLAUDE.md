# Chess_Bot — notes for Claude Code

Entry for IIT Bombay Quant Club's **Chessbot League 2026** (Winter of Quants). Read `docs/DEV_LOG.md` for the development and results log, and `problem_statement.pdf` for the full rules.

## The submission
- ONLY `my_bot/bot.py` is submitted: one file of at most 100 KB, plus `my_bot/README.md`. Everything (search, evaluation, tables) must live in that one file. No helper modules or data files.
- Interface: `get_move(board: chess.Board, time_limit: float) -> chess.Move`. It must return a move from `board.legal_moves`.
- Python 3.11. Only the stdlib, `chess==1.11.2` and `numpy` are available. 1 core, 256 MB RAM.
- Time per move: 0.25 s (R1), 0.5 s (R2), 1 s (finals), plus 50 ms tolerance. The arena PC may be slower, so keep the hard stop at about 70% of the limit.
- Chess960 every game. The finals add a **surprise rule change**, so NEVER hard-code chess rules. Use python-chess for legality, check and game end (`outcome()`, `is_variant_end()`).

## Banned (disqualification)
Other engines (Stockfish, Sunfish, …, including `chess.engine`), opening books, tablebases, pretrained nets, threads or processes, network, `exec`/`eval`/`compile`, pickle/base64/zlib/marshal and similar. There is a code-similarity check against public engines, so write original code and don't copy engine source or typed-in PST tables from public engines. The owner must be able to explain every algorithm in a viva, so keep the code clear and commented.

## Workflow
1. Work on `my_bot/bot.py`.
2. Test the new version against the previous snapshot: `python tools/match.py --a my_bot --b versions/vN.py --pairs 25`. Only keep changes that score better (>55% over 50+ games, or clearly faster at equal strength).
3. Check for zero timeouts or crashes, then run `python make_submission.py` (must say PASSED). Delete `submission.zip` before committing.
4. When a version is accepted, copy it to `versions/vN+1.py` and add a row to the docs/DEV_LOG.md results log.
5. `core/` is the official referee. Do not edit it.
