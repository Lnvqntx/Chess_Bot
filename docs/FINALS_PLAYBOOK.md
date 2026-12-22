# Finals playbook (prepared, not used: we did not qualify)

If we make the top 8, the organisers reveal a rule change and we get 24 hours to adapt. Time per move in the finals: **1.0 s**.

## How our bot reacts right now (no changes)
- `get_move` uses our own fast engine **only** for a plain `chess.Board` with standard rules.
- **Any other board class** (a variant from `core/variants.py`, or the organisers' new rule) goes straight to the **v5 engine**, which uses python-chess for every rule. That means the bot already plays **legal** moves under any new rule, just about half as fast and with an evaluation written for normal chess.

## Step-by-step when the rule is announced
1. **Read the rule and find how it's implemented.** Is it a python-chess variant board (e.g. `ThreeCheckBoard`, `AtomicBoard`) or a custom subclass in their kit? Get the updated kit and look at `core/variants.py`.
2. **Run it as is first:** `python tools/match.py --a my_bot --b level2 --pairs 5 --variant <new>`. No crashes means we have a safe fallback submission straight away.
3. **Decide which engine runs it:**
   - If the change is small and our own move generator can model it exactly (e.g. no castling, a different piece move, a different win condition), extend the fast engine and **re-run the perft check against the organisers' python-chess board** (`tools/perft_check.py`, adapted). Use it only if perft matches 100%.
   - Otherwise keep the v5 engine (python-chess decides the rules) and only change the evaluation.
4. **Adapt the evaluation to what the new rule rewards** (this is where most of the strength is):
   - New win condition (e.g. king to the centre, N checks): add a strong term for progress toward it, and a matching danger term for the opponent.
   - Material changes meaning (e.g. antichess, atomic): flip or reweight piece values and king safety.
   - Re-check that mate/draw scoring comes only from `board.outcome()` / `is_variant_end()`.
5. **Test:** new version vs the unchanged bot under the new rule, 20+ pairs at 1.0 s; no timeouts; memory under 180 MB; `make_submission.py` PASSED.
6. **Submit early**, at least 3 hours before the 24 h deadline.

## Claude Code prompt for the day
```
The finals rule change is: <PASTE THE RULE>. Updated kit files: <describe/attach>.
Following CLAUDE.md and FINALS.md: (1) check the current bot runs under the new rule with no crashes;
(2) decide whether the fast engine can model it exactly (perft must match python-chess 100%) or
whether to stay on the v5/python-chess engine; (3) adapt the evaluation to what the rule rewards;
(4) test new vs current bot under the new rule at 1.0 s, 20+ pairs, zero timeouts; make_submission
PASSED. Keep it simple and explain each change for the viva. Open one PR.
```
