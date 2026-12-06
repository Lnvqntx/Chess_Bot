# Team name: <your team name>

**Members:** Lochan (<roll number>)

## Our approach
- **Search:** iterative deepening negamax with alpha-beta pruning. The bot searches 1, 2, 3… moves deep and keeps the best move found so far. The best move from each depth is searched first at the next one.
- **Transposition table:** a dictionary keyed by a hash of the position (python-chess's transposition key) stores the depth, score, bound type (exact / lower / upper) and best move of every searched position. If the same position comes up again, by another move order or at the next depth, the stored result is reused, or at least its best move is tried first. Mate scores are stored relative to the position, not the root. The table is kept between moves and emptied when it passes 400,000 entries (about 120 MB).
- **Quiescence search:** at the end of each line the bot keeps playing out captures (and check evasions) until the position is quiet, so it doesn't misjudge positions in the middle of an exchange.
- **Move ordering:** the transposition-table move first, then promotions and captures (most valuable victim, least valuable attacker), then "killer" quiet moves that caused cut-offs at the same depth, then other quiet moves by their history score (how often they caused cut-offs).
- **Evaluation:** material plus piece-square tables generated from simple rules (centralisation, pawn advancement, king safety vs king activity), blended between middlegame and endgame values by the material left on the board. Bishop pair bonus. The middlegame and endgame tables are pre-blended for each game phase, so each piece needs one table lookup.
- **Time:** hard stop at about 70% of the move's time limit. A new depth is started only if its predicted time (from how long the previous depths took) leaves room to finish at least its first move. If time runs out during a depth that has already found a better move than the previous best, that move is played. Any error falls back to the best move found so far.
- **Rules:** all legality and game-end logic comes from python-chess (`legal_moves`, `outcome()`, `is_variant_end()`). Nothing is hard-coded, so rule changes work automatically.

## AI tools used
Claude (Anthropic) helped with planning, writing code and building the testing tools. Every part was reviewed and is understood by the team.
