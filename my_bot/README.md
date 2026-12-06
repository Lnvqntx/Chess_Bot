# Team name: <your team name>

**Members:** Lochan (<roll number>)

## Our approach
- **Search:** iterative deepening negamax with alpha-beta pruning. The bot searches 1, 2, 3… moves deep until its time budget runs out and keeps the best move from the last completed depth. The best move from each depth is tried first at the next one.
- **Quiescence search:** at the end of each line the bot keeps playing out captures (and check evasions) until the position is quiet, so it doesn't misjudge positions in the middle of an exchange.
- **Move ordering:** promotions and captures first (most valuable victim, least valuable attacker), then "killer" quiet moves that caused cut-offs at the same depth before.
- **Evaluation:** material plus piece-square tables generated from simple rules (centralisation, pawn advancement, king safety vs king activity), blended between middlegame and endgame values by the material left on the board. Bishop-pair bonus.
- **Time:** hard stop at about 70% of the move's time limit, and no new depth is started past half the budget. Any error falls back to the best move found so far.
- **Rules:** all legality and game-end logic comes from python-chess (`legal_moves`, `outcome()`, `is_variant_end()`). Nothing is hard-coded, so rule changes work automatically.

## AI tools used
Claude (Anthropic) helped with planning, writing code and building the testing tools. Every part was reviewed and is understood by the team.
