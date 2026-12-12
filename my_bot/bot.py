"""
Chessbot League 2026 - our bot (v7).

How it thinks, in one paragraph:
  get_move() runs ITERATIVE DEEPENING: it searches 1 move deep, then 2, then 3 ...
  until the time budget is used up, always remembering the best move of the last
  finished search. Each search is NEGAMAX with ALPHA-BETA PRUNING (minimax that
  skips lines that cannot change the result). At the end of each line, a
  QUIESCENCE SEARCH keeps playing captures until the position is quiet, so the bot
  does not misjudge a position in the middle of an exchange. Positions are scored
  by EVALUATE(): material + piece-square tables, blended between middlegame and
  endgame values by how much material is left (a "tapered" evaluation), plus pawn
  structure, king safety and rook placement.

New in v2 (search deeper in the same time; the evaluation is unchanged):
  * a TRANSPOSITION TABLE remembers results for positions already searched;
  * MOVE ORDERING: the table's best move first, then captures (MVV-LVA),
    killer moves, then quiet moves by their HISTORY score;
  * TIME MANAGEMENT: a new depth is started only if it is likely to get far enough,
    and an unfinished depth can still change the move if it already found a better one;
  * SPEED-UPS: a faster evaluate(), faster move ordering and our own repetition check.
  (A check extension was tried as well; it scored worse in testing, so it is not used.)

New in v3 (a better evaluation; the search is the same as v2):
  * PAWN STRUCTURE: passed pawns (bonus by rank, bigger in the endgame), doubled
    and isolated pawns; cached by pawn bitboards because pawns rarely move;
  * KING SAFETY (middlegame only): pawn shield in front of the king, and a penalty
    for enemy pieces attacking the squares around the king;
  * ROOKS on open and half-open files;
  * TIME: the hard stop is now 75% of the limit (was 70%), and a new depth is
    started a bit more often.
  (Mobility was tried as well; it cost 14% of the speed and scored 47%, so it is not used.)

New in v4 (a smarter search: skip hopeless lines, look deeper; evaluation unchanged):
  * LATE MOVE REDUCTIONS: late quiet moves are searched 1 ply less deep (with 4+
    plies left), and searched again at full depth if they turn out to beat alpha;
  * FUTILITY PRUNING: 1-2 plies from the leaves, quiet moves are skipped when the
    position is so far below alpha that a quiet move cannot save it;
  * DELTA PRUNING in quiescence: captures that cannot lift the score to alpha even
    if the captured piece is won for free are skipped;
  * CHECK EXTENSION: positions in check are searched 1 ply deeper (capped).
  Futility and delta pruning are only used under standard rules (see PRUNING_VARIANTS).
  (Also tried, one at a time, and dropped because they did not win their match at
  0.25 s/move: principal variation search 44.5% over 100 games, null-move pruning
  51%, aspiration windows 47%. At our depth of 3-4 plies they gain too little.)

New in v5 (winning won games, using the clock better):
  * MOP-UP: with a big material lead in a late endgame, the side ahead is rewarded
    for driving the enemy king to the edge and bringing its own king closer, so
    K+R vs K, K+B+N vs K etc. are actually mated (see mop_up());
  * DRAW CONTEMPT: when clearly ahead, a repetition / 50-move draw / stalemate counts
    as slightly worse than 0, so the bot does not drift into a draw (see get_move());
  * TIME USE: hard stop at 80% of the limit (was 75%), and a new depth is started more
    readily, more so when the best move just changed: about 0.18 s per move at 0.25 s
    instead of 0.14 s;
  * all evaluation weights are named in one block (see "Evaluation weights"), so
    they can be tuned. Texel tuning on our own self-play games was tried
    (tools/selfplay.py, tools/tune.py) but the tuned weights did not beat the
    hand-set ones (50.5% over 200 games), so the hand-set values are kept.

New in v6b (the same search and evaluation, about 1.8x faster; see the "v6" section
at the end of the file):
  * our OWN BOARD: bitboards (one int per piece type and colour), moves as ints,
    make/unmake in place, incremental Zobrist key and material + piece-square score;
  * our OWN MOVE GENERATOR for Chess960 (castling, en passant, promotions):
    pseudo-legal moves, legal if our king is not attacked after the move;
  * FastSearcher = v5's Searcher on that board (plus: TT move tried before the other
    moves are generated, an evaluation cache, insufficient material as a draw);
  * used ONLY for a plain chess.Board under standard rules. Any other board (variants,
    the finals' rule change) uses the v5 engine below, and so does any surprise: the
    fast engine's move must be in python-chess's legal moves, and any error hands
    over to the v5 engine (see get_move at the very end).

New in v7 (safety only, no new features): the hard stop is back at 75% of the limit
(v5/v6b: 80%) for extra margin on a slower arena PC.

Rules are never hard-coded for anything but standard chess: in every other case legal
moves, checks and game endings all come from python-chess, so the bot keeps working
if the finals change the rules. Our own standard-chess rules are checked against
python-chess with perft (tools/perft_check.py).
"""

import gc
import time

import chess
from chess import BB_SQUARES

# ---------------------------------------------------------------------------
# Evaluation weights (v5: all in one place)
# ---------------------------------------------------------------------------
# Every number the evaluation uses is a named weight in this block, in centipawns.
# "_MG" weights count in the middlegame, "_EG" weights in the endgame; evaluate()
# blends the two by the game phase (a "tapered" evaluation). The derived tables
# (piece-square tables, blended tables, ...) are built from these weights by
# init_eval() below. tools/tune.py can fit these weights to the results of our own
# self-play games (Texel tuning, see the README). The fitted weights did not play
# better than these hand-set ones in testing (PLAN.md), so the values here are still
# our own hand-set choices (the same as v4).
PAWN, KNIGHT, BISHOP, ROOK, QUEEN, KING = 1, 2, 3, 4, 5, 6

# Piece values, indexed by piece type (the king has no value: both sides always have one).
VALUE_MG = [0, 82, 317, 357, 477, 1025, 0]
VALUE_EG = [0, 94, 266, 289, 512, 928, 0]

# Piece-square tables are built from simple rules, not typed-in numbers. Each rule
# has a weight; the square's "features" used by the rules (White's point of view,
# rank 0 = own back rank; mirrored for Black):
#   centre       0 on the edge .. 3 in the four centre squares
#   centre_files 0 on the a/h file .. 3 on the d/e file
#   rank         0 .. 7, counted from the piece's own side
PAWN_ADVANCE_MG = 6          # per rank advanced (rank - 1)
PAWN_ADVANCE2_MG = 0         # per (rank - 1)^2: pushing gets more valuable further up
PAWN_ADVANCE_EG = 0
PAWN_ADVANCE2_EG = 4
PAWN_CENTRE_MG = 5           # per centre_files, for pawns on ranks 3-5 (a centre pawn duo)
PAWN_CENTRE_EG = 0
PAWN_DE_HOME_MG = -10        # a d/e pawn still on its starting square blocks the pieces
KNIGHT_CENTRE_MG = 12        # per centre step: knights love the centre, hate the rim
KNIGHT_CENTRE_EG = 8
KNIGHT_OUTPOST_MG = 6        # knight on the enemy half of the board (rank >= 5)
BISHOP_CENTRE_MG = 6
BISHOP_CENTRE_EG = 5
BISHOP_GOOD_RANK_MG = 4      # bishop on rank 2 or 5 (long diagonals, safe squares)
ROOK_SEVENTH_MG = 15         # rook on the 7th rank attacks pawns and cuts off the king
ROOK_SEVENTH_EG = 10
ROOK_BACK_CENTRE_MG = 3      # per centre_files, rook on its back rank (ready for central files)
QUEEN_CENTRE_MG = 3
QUEEN_CENTRE_EG = 6
QUEEN_EARLY_MG = -8          # queen far up the board (rank >= 6) too early is a target
KING_HOME_MG = 30            # middlegame: king on its back rank ...
KING_HOME_CENTRE_MG = -10    # ... per centre_files (corners are safer than the middle)
KING_RANK_MG = -15           # ... per rank it has walked up the board
KING_CENTRE_EG = 12          # endgame: per centre step, the king should be active

# Rank and file corrections that the tuner may learn on top of the rules above. All
# 0 here: the tuned corrections were not kept (see the note at the top of this block). PST_RANK_*[piece][rank] (rank 0 = own back rank) and
# PST_FILE_*[piece][file pair] (0 = a/h file, 1 = b/g, 2 = c/f, 3 = d/e) are simply
# added to the square's bonus: bonus(sq) = rules(sq) + RANK[rank] + FILE[file pair].
PST_RANK_MG = [
    [0, 0, 0, 0, 0, 0, 0, 0],                   # -
    [0, 0, 0, 0, 0, 0, 0, 0],                   # pawn
    [0, 0, 0, 0, 0, 0, 0, 0],                   # knight
    [0, 0, 0, 0, 0, 0, 0, 0],                   # bishop
    [0, 0, 0, 0, 0, 0, 0, 0],                   # rook
    [0, 0, 0, 0, 0, 0, 0, 0],                   # queen
    [0, 0, 0, 0, 0, 0, 0, 0],                   # king
]
PST_RANK_EG = [
    [0, 0, 0, 0, 0, 0, 0, 0],                   # -
    [0, 0, 0, 0, 0, 0, 0, 0],                   # pawn
    [0, 0, 0, 0, 0, 0, 0, 0],                   # knight
    [0, 0, 0, 0, 0, 0, 0, 0],                   # bishop
    [0, 0, 0, 0, 0, 0, 0, 0],                   # rook
    [0, 0, 0, 0, 0, 0, 0, 0],                   # queen
    [0, 0, 0, 0, 0, 0, 0, 0],                   # king
]
PST_FILE_MG = [
    [0, 0, 0, 0],                               # -
    [0, 0, 0, 0],                               # pawn
    [0, 0, 0, 0],                               # knight
    [0, 0, 0, 0],                               # bishop
    [0, 0, 0, 0],                               # rook
    [0, 0, 0, 0],                               # queen
    [0, 0, 0, 0],                               # king
]
PST_FILE_EG = [
    [0, 0, 0, 0],                               # -
    [0, 0, 0, 0],                               # pawn
    [0, 0, 0, 0],                               # knight
    [0, 0, 0, 0],                               # bishop
    [0, 0, 0, 0],                               # rook
    [0, 0, 0, 0],                               # queen
    [0, 0, 0, 0],                               # king
]

# Bishop pair (two bishops cover both square colours).
BISHOP_PAIR_MG = 30
BISHOP_PAIR_EG = 50

# Pawn structure (see _pawn_side): passed-pawn bonus by rank (0 = own back rank;
# ranks 0 and 7 cannot hold a pawn), and penalties per doubled / isolated pawn.
PASSED_MG = [0, 0, 5, 10, 20, 35, 55, 0]
PASSED_EG = [0, 0, 10, 20, 35, 60, 90, 0]
DOUBLED_MG = -10
DOUBLED_EG = -20
ISOLATED_MG = -10
ISOLATED_EG = -10

# Rooks on open files (no pawns) and half-open files (no own pawn).
ROOK_OPEN_MG = 25
ROOK_OPEN_EG = 10
ROOK_HALF_OPEN_MG = 12
ROOK_HALF_OPEN_EG = 6

# King safety (middlegame only, see king_safety): pawn shield per pawn 1 / 2 ranks in
# front of the king, and "attack units" per enemy piece type attacking the king zone
# (in quarters: the penalty is units * ATTACK_SCALE[number of attackers] / 4).
SHIELD_NEAR = 12
SHIELD_FAR = 6
ATTACK_UNITS = [0, 0, 8, 8, 12, 20, 0]                # N, B = 8 (2 units), R = 12, Q = 20
ATTACK_SCALE = [0, 0, 8, 12, 15, 17, 18, 19, 20]      # not tuned: shape of the "many attackers" curve

# Mop-up (see mop_up): bonus per step of the losing king's distance from the centre,
# and per step the kings are closer together.
MOPUP_EDGE = 10
MOPUP_CLOSE = 4

# Names of all tuned weights, for tools/tune.py (lists are tuned element by element).
TUNED_WEIGHTS = [
    "VALUE_MG", "VALUE_EG",
    "PAWN_ADVANCE_MG", "PAWN_ADVANCE2_MG", "PAWN_ADVANCE_EG", "PAWN_ADVANCE2_EG",
    "PAWN_CENTRE_MG", "PAWN_CENTRE_EG", "PAWN_DE_HOME_MG",
    "KNIGHT_CENTRE_MG", "KNIGHT_CENTRE_EG", "KNIGHT_OUTPOST_MG",
    "BISHOP_CENTRE_MG", "BISHOP_CENTRE_EG", "BISHOP_GOOD_RANK_MG",
    "ROOK_SEVENTH_MG", "ROOK_SEVENTH_EG", "ROOK_BACK_CENTRE_MG",
    "QUEEN_CENTRE_MG", "QUEEN_CENTRE_EG", "QUEEN_EARLY_MG",
    "KING_HOME_MG", "KING_HOME_CENTRE_MG", "KING_RANK_MG", "KING_CENTRE_EG",
    "PST_RANK_MG", "PST_RANK_EG", "PST_FILE_MG", "PST_FILE_EG",
    "BISHOP_PAIR_MG", "BISHOP_PAIR_EG",
    "PASSED_MG", "PASSED_EG", "DOUBLED_MG", "DOUBLED_EG", "ISOLATED_MG", "ISOLATED_EG",
    "ROOK_OPEN_MG", "ROOK_OPEN_EG", "ROOK_HALF_OPEN_MG", "ROOK_HALF_OPEN_EG",
    "SHIELD_NEAR", "SHIELD_FAR", "ATTACK_UNITS",
    "MOPUP_EDGE", "MOPUP_CLOSE",
]

# How much each piece counts towards "middlegame-ness" (24 = all pieces on board).
PHASE_WEIGHT = [0, 0, 1, 1, 2, 4, 0]
MAX_PHASE = 24

MATE = 100000
MATE_BOUND = MATE - 1000          # scores above this mean "forced mate found"
INF = 10 * MATE


def _square_tables():
    """Piece-square bonuses from the rules above, White's point of view.
    Returns mg[piece][sq], eg[piece][sq] (piece values not included)."""
    mg = [[0] * 64 for _ in range(7)]
    eg = [[0] * 64 for _ in range(7)]
    for sq in range(64):
        f, r = chess.square_file(sq), chess.square_rank(sq)
        c = min(f, 7 - f, r, 7 - r)                 # 0 on the edge ... 3 in the centre
        cf = 3 - min(f, 7 - f)                      # 0 on a/h file ... 3 on d/e file
        if 1 <= r <= 6:
            a = r - 1
            mg[PAWN][sq] = (PAWN_ADVANCE_MG * a + PAWN_ADVANCE2_MG * a * a
                            + (PAWN_CENTRE_MG * cf if 2 <= r <= 4 else 0)
                            + (PAWN_DE_HOME_MG if r == 1 and cf == 3 else 0))
            eg[PAWN][sq] = (PAWN_ADVANCE_EG * a + PAWN_ADVANCE2_EG * a * a
                            + (PAWN_CENTRE_EG * cf if 2 <= r <= 4 else 0))
        mg[KNIGHT][sq] = KNIGHT_CENTRE_MG * c + (KNIGHT_OUTPOST_MG if r >= 4 else 0)
        eg[KNIGHT][sq] = KNIGHT_CENTRE_EG * c
        mg[BISHOP][sq] = BISHOP_CENTRE_MG * c + (BISHOP_GOOD_RANK_MG if r == 1 or r == 4 else 0)
        eg[BISHOP][sq] = BISHOP_CENTRE_EG * c
        mg[ROOK][sq] = (ROOK_SEVENTH_MG if r == 6 else 0) + (ROOK_BACK_CENTRE_MG * cf if r == 0 else 0)
        eg[ROOK][sq] = ROOK_SEVENTH_EG if r == 6 else 0
        mg[QUEEN][sq] = QUEEN_CENTRE_MG * c + (QUEEN_EARLY_MG if r >= 5 else 0)
        eg[QUEEN][sq] = QUEEN_CENTRE_EG * c
        mg[KING][sq] = (KING_HOME_MG + KING_HOME_CENTRE_MG * cf) if r == 0 else KING_RANK_MG * r
        eg[KING][sq] = KING_CENTRE_EG * c
        for p in range(1, 7):
            mg[p][sq] += PST_RANK_MG[p][r] + PST_FILE_MG[p][3 - cf]
            eg[p][sq] += PST_RANK_EG[p][r] + PST_FILE_EG[p][3 - cf]
    return mg, eg


def _blend(mg, eg):
    """[mg * phase + eg * (24 - phase) for every phase 0..24] (see BLEND below)."""
    return [mg * ph + eg * (MAX_PHASE - ph) for ph in range(MAX_PHASE + 1)]


def init_eval():
    """Build every table evaluate() uses from the weights above. Called once at
    start-up (and by tools/tune.py after it changes a weight)."""
    global BLEND, BISHOP_PAIR, ROOK_OPEN, ROOK_HALF_OPEN, DELTA_GAIN
    mg, eg = _square_tables()
    # Final tables per colour with the piece values baked in, pre-blended by phase:
    #   BLEND[phase][colour][piece][sq] = MG * phase + EG * (24 - phase)
    # so evaluate() needs one lookup per piece, and divides by 24 once at the end.
    # (25 * 2 * 7 * 64 = 22,400 numbers.)
    BLEND = [[[[0] * 64 for _ in range(7)] for _ in range(2)] for _ in range(MAX_PHASE + 1)]
    for p in range(1, 7):
        for sq in range(64):
            for colour, s in ((chess.WHITE, sq), (chess.BLACK, chess.square_mirror(sq))):
                m, e = VALUE_MG[p] + mg[p][s], VALUE_EG[p] + eg[p][s]
                for ph in range(MAX_PHASE + 1):
                    BLEND[ph][colour][p][sq] = m * ph + e * (MAX_PHASE - ph)
    BISHOP_PAIR = _blend(BISHOP_PAIR_MG, BISHOP_PAIR_EG)
    ROOK_OPEN = _blend(ROOK_OPEN_MG, ROOK_OPEN_EG)
    ROOK_HALF_OPEN = _blend(ROOK_HALF_OPEN_MG, ROOK_HALF_OPEN_EG)
    # Value of a captured piece, for delta pruning in quiescence.
    DELTA_GAIN = [0] + [max(VALUE_MG[p], VALUE_EG[p], 0) for p in range(1, 7)]
    PAWN_CACHE.clear()


# ---------------------------------------------------------------------------
# Pawn structure (new in v3)
# ---------------------------------------------------------------------------
# All values are our own choices (centipawns), (middlegame, endgame):
#   * PASSED pawn (no enemy pawn in front of it on its own or a neighbouring file,
#     so no pawn can stop it): bonus grows with how far it has advanced, and is
#     bigger in the endgame, where there are fewer pieces left to stop it.
#     Indexed by the rank counted from the pawn's own side (0 = own back rank).
#   * DOUBLED pawns (two on one file): the back one is blocked by its own pawn and
#     they cannot protect each other.
#   * ISOLATED pawn (no friendly pawn on either neighbouring file): no pawn can
#     ever defend it, so pieces have to.
# (The weights are in the "Evaluation weights" block at the top.)

FILE_MASK = [chess.BB_FILES[f] for f in range(8)]
ADJACENT_FILES = [(FILE_MASK[f - 1] if f > 0 else 0) | (FILE_MASK[f + 1] if f < 7 else 0)
                  for f in range(8)]


def _pawn_masks():
    """For each colour and square: PASSED_MASK = squares in front of the pawn on its
    own and the neighbouring files (enemy pawns there could block or capture it);
    FRONT_SPAN = squares in front of it on its own file."""
    passed = [[0] * 64, [0] * 64]
    front = [[0] * 64, [0] * 64]
    for sq in range(64):
        f, r = chess.square_file(sq), chess.square_rank(sq)
        ahead_white = 0       # ranks above r (White moves up the board)
        for rank in range(r + 1, 8):
            ahead_white |= chess.BB_RANKS[rank]
        ahead_black = 0       # ranks below r (Black moves down)
        for rank in range(0, r):
            ahead_black |= chess.BB_RANKS[rank]
        for colour, ahead in ((chess.WHITE, ahead_white), (chess.BLACK, ahead_black)):
            passed[colour][sq] = (FILE_MASK[f] | ADJACENT_FILES[f]) & ahead
            front[colour][sq] = FILE_MASK[f] & ahead
    return passed, front


PASSED_MASK, FRONT_SPAN = _pawn_masks()


def _pawn_side(own, enemy, colour):
    """(mg, eg) pawn-structure score for one side's pawns."""
    mg = eg = 0
    bb = own
    while bb:
        low = bb & -bb
        bb ^= low
        sq = low.bit_length() - 1
        f = sq & 7
        if not own & ADJACENT_FILES[f]:
            mg += ISOLATED_MG
            eg += ISOLATED_EG
        # Passed: no enemy pawn ahead on this or a neighbouring file. With doubled
        # pawns only the front one counts (the back one is blocked by its own pawn).
        if not enemy & PASSED_MASK[colour][sq] and not own & FRONT_SPAN[colour][sq]:
            rank = sq >> 3 if colour == chess.WHITE else 7 - (sq >> 3)
            mg += PASSED_MG[rank]
            eg += PASSED_EG[rank]
    for f in range(8):
        n = (own & FILE_MASK[f]).bit_count()
        if n > 1:
            mg += DOUBLED_MG * (n - 1)
            eg += DOUBLED_EG * (n - 1)
    return mg, eg


# Rooks on open files (new in v3, step 3). A rook is strongest on a file with no
# pawns at all (OPEN: it attacks all the way through) and still good on a file with
# no pawn of its own (HALF-OPEN: it presses on an enemy pawn). Our own numbers,
# (middlegame, endgame). Rooks on the 7th rank are already rewarded by the
# piece-square tables, so there is no separate 7th-rank term.
# (Weights ROOK_OPEN_* / ROOK_HALF_OPEN_* at the top; blended tables built in init_eval().)


def _files_with(pawns):
    """All squares of every file that has at least one of these pawns."""
    files = 0
    for f in range(8):
        if pawns & FILE_MASK[f]:
            files |= FILE_MASK[f]
    return files


# Pawns move rarely, so the same pawn structure comes up again and again in a search.
# Cache its score: key = both sides' pawn bitboards packed into one int (white in the
# low 64 bits, black above them), value = (mg, eg) from White's point of view, plus
# the open files, White's half-open files and Black's half-open files (as bitboards
# of whole files; they depend only on the pawns, so they are cached too).
PAWN_CACHE = {}
PAWN_CACHE_MAX = 50_000       # a few MB at most; emptied when full


def pawn_structure(white_pawns, black_pawns):
    key = white_pawns | (black_pawns << 64)
    entry = PAWN_CACHE.get(key)
    if entry is None:
        wmg, weg = _pawn_side(white_pawns, black_pawns, chess.WHITE)
        bmg, beg = _pawn_side(black_pawns, white_pawns, chess.BLACK)
        white_files, black_files = _files_with(white_pawns), _files_with(black_pawns)
        open_files = chess.BB_ALL & ~(white_files | black_files)
        entry = (wmg - bmg, weg - beg, open_files,
                 black_files & ~white_files,       # half-open for White
                 white_files & ~black_files)       # half-open for Black
        if len(PAWN_CACHE) >= PAWN_CACHE_MAX:
            PAWN_CACHE.clear()
        PAWN_CACHE[key] = entry
    return entry


# ---------------------------------------------------------------------------
# King safety (new in v3; middlegame only)
# ---------------------------------------------------------------------------
# Two parts, both our own numbers (centipawns), scaled by the game phase so they
# fade away as pieces come off (an endgame king should be active, not hidden):
#   * PAWN SHIELD: own pawns on the three files around the king, one or two ranks
#     in front of it, keep attackers away.
#   * ATTACKERS: enemy knights, bishops, rooks and queens that attack the KING ZONE
#     (the king's square and the squares next to it). Each attacker adds "attack
#     units" by its type; the total is multiplied by a factor that grows with the
#     number of attackers, because one piece alone rarely mates, but several do.
# The masks are built for every square, so this works wherever the king stands
# (Chess960 castling puts it on different files). With no king (some variants) the
# term is 0; with several kings, only one of them is looked at.
# (Weights SHIELD_NEAR, SHIELD_FAR, ATTACK_UNITS, ATTACK_SCALE at the top.)

KING_ZONE = [chess.BB_KING_ATTACKS[sq] | chess.BB_SQUARES[sq] for sq in range(64)]
# Attacks of a bishop / rook on an EMPTY board, a cheap first test ("could it ever
# reach the zone?") before computing its real, blocked attacks.
DIAG_RAYS = [chess.BB_DIAG_ATTACKS[sq][0] for sq in range(64)]
ORTHO_RAYS = [chess.BB_RANK_ATTACKS[sq][0] | chess.BB_FILE_ATTACKS[sq][0] for sq in range(64)]
DIAG_MASKS, DIAG_ATTACKS = chess.BB_DIAG_MASKS, chess.BB_DIAG_ATTACKS
RANK_MASKS, RANK_ATTACKS = chess.BB_RANK_MASKS, chess.BB_RANK_ATTACKS
FILE_MASKS, FILE_ATTACKS = chess.BB_FILE_MASKS, chess.BB_FILE_ATTACKS
KNIGHT_ATTACKS = chess.BB_KNIGHT_ATTACKS


def _shield_masks():
    """near[colour][king_sq] = squares 1 rank in front of the king, far[...] = 2 ranks
    in front, on the king's file and its neighbours. Empty past the edge of the board."""
    near = [[0] * 64, [0] * 64]
    far = [[0] * 64, [0] * 64]
    for sq in range(64):
        f, r = chess.square_file(sq), chess.square_rank(sq)
        files = FILE_MASK[f] | ADJACENT_FILES[f]
        for colour, step in ((chess.WHITE, 1), (chess.BLACK, -1)):
            if 0 <= r + step <= 7:
                near[colour][sq] = files & chess.BB_RANKS[r + step]
            if 0 <= r + 2 * step <= 7:
                far[colour][sq] = files & chess.BB_RANKS[r + 2 * step]
    return near, far


SHIELD_NEAR_MASK, SHIELD_FAR_MASK = _shield_masks()


def king_safety(king, own_pawns, colour, knights, diag, ortho, queens, occ):
    """Middlegame king-safety score of one side (positive = safe).
    king / own_pawns: that side's king and pawns; knights, diag (bishops + queens),
    ortho (rooks + queens), queens: the ENEMY's pieces; occ: all pieces.
    Returns 0 if the side has no king (possible in some variants)."""
    if not king:
        return 0
    ksq = king.bit_length() - 1
    score = (SHIELD_NEAR * (own_pawns & SHIELD_NEAR_MASK[colour][ksq]).bit_count()
             + SHIELD_FAR * (own_pawns & SHIELD_FAR_MASK[colour][ksq]).bit_count())

    zone = KING_ZONE[ksq]
    attackers = units = 0
    bb = knights
    while bb:
        low = bb & -bb
        bb ^= low
        if KNIGHT_ATTACKS[low.bit_length() - 1] & zone:
            attackers += 1
            units += ATTACK_UNITS[KNIGHT]
    bb = diag | ortho                  # bishops, rooks and queens
    while bb:
        low = bb & -bb
        bb ^= low
        sq = low.bit_length() - 1
        reach = 0
        if low & diag and DIAG_RAYS[sq] & zone:
            reach = DIAG_ATTACKS[sq][DIAG_MASKS[sq] & occ]
        if low & ortho and ORTHO_RAYS[sq] & zone:
            reach |= RANK_ATTACKS[sq][RANK_MASKS[sq] & occ] | FILE_ATTACKS[sq][FILE_MASKS[sq] & occ]
        if reach & zone:
            attackers += 1
            units += ATTACK_UNITS[QUEEN if low & queens else (BISHOP if low & diag else ROOK)]
    if attackers > 8:
        attackers = 8
    return score - (units * ATTACK_SCALE[attackers]) // 4      # units are in quarters


# ---------------------------------------------------------------------------
# Mop-up (new in v5)
# ---------------------------------------------------------------------------
# With a big material lead and few pieces left (e.g. K+R vs K, K+Q vs K+minor),
# winning needs a plan the search is too shallow to see: drive the enemy king to
# the edge of the board (where it has few squares and can be mated) and bring our
# own king close to help. So the side that is ahead gets a bonus for
#   * EDGE: how far the losing king is from the centre (0 in the middle .. 6 in a corner),
#   * CLOSE: how near the two kings are (14 - Manhattan distance between them).
# Weights MOPUP_EDGE / MOPUP_CLOSE at the top. Only used when the game phase is low
# (MOPUP_MAX_PHASE: e.g. at most a queen + minor or two rooks left in total) and the
# material lead, counted in plain pawn units (P 1, N 3, B 3, R 5, Q 9), is at least
# MOPUP_MIN_LEAD (a minor piece). Fixed units, not the tuned values, so the switch
# itself does not move while the weights are tuned.
MOPUP_MAX_PHASE = 8
MOPUP_MIN_LEAD = 3
MOPUP_UNITS = [0, 1, 3, 3, 5, 9, 0]
MOPUP_ON = [True]      # switched off in get_move() under rules where it may not help

# Distance from the centre: 0 on d4/e4/d5/e5 ... 6 in a corner.
CENTRE_DIST = [max(3 - (sq & 7), (sq & 7) - 4) + max(3 - (sq >> 3), (sq >> 3) - 4) for sq in range(64)]


def material_lead(occ_w, occ_b, pawns, knights, bishops, rooks, queens):
    """White's material lead in plain pawn units (MOPUP_UNITS), for mop_up()."""
    lead = 0
    for p, bb in ((PAWN, pawns), (KNIGHT, knights), (BISHOP, bishops), (ROOK, rooks), (QUEEN, queens)):
        lead += MOPUP_UNITS[p] * ((bb & occ_w).bit_count() - (bb & occ_b).bit_count())
    return lead


def mop_up(king_w, king_b, lead):
    """Mop-up bonus from White's point of view (0 unless one side is clearly winning).
    king_w / king_b: the kings' bitboards; lead: material_lead() (v6: shared by both engines)."""
    if not king_w or not king_b or king_w & (king_w - 1) or king_b & (king_b - 1):
        return 0                                     # not exactly one king each (variants)
    if -MOPUP_MIN_LEAD < lead < MOPUP_MIN_LEAD:
        return 0
    wk, bk = king_w.bit_length() - 1, king_b.bit_length() - 1
    close = 14 - abs((wk & 7) - (bk & 7)) - abs((wk >> 3) - (bk >> 3))
    if lead > 0:
        return MOPUP_EDGE * CENTRE_DIST[bk] + MOPUP_CLOSE * close
    return -(MOPUP_EDGE * CENTRE_DIST[wk] + MOPUP_CLOSE * close)


init_eval()                # build the evaluation tables from the weights


def evaluate(board):
    """Score of the position from the side to move's point of view (centipawns)."""
    pawns, knights, bishops = board.pawns, board.knights, board.bishops
    rooks, queens, kings = board.rooks, board.queens, board.kings
    # Game phase: 24 with all pieces on the board, 0 with only kings and pawns.
    phase = (PHASE_WEIGHT[KNIGHT] * knights.bit_count() + PHASE_WEIGHT[BISHOP] * bishops.bit_count()
             + PHASE_WEIGHT[ROOK] * rooks.bit_count() + PHASE_WEIGHT[QUEEN] * queens.bit_count())
    if phase > MAX_PHASE:
        phase = MAX_PHASE
    table_w = BLEND[phase][chess.WHITE]
    table_b = BLEND[phase][chess.BLACK]
    occ_w = board.occupied_co[chess.WHITE]
    occ_b = board.occupied_co[chess.BLACK]
    score = 0
    for p, bb in ((PAWN, pawns), (KNIGHT, knights), (BISHOP, bishops),
                  (ROOK, rooks), (QUEEN, queens), (KING, kings)):
        # Walk over the set bits of each bitboard: lowest bit = bb & -bb,
        # its square = bit_length() - 1, then clear it.
        w = bb & occ_w
        if w:
            t = table_w[p]
            while w:
                low = w & -w
                score += t[low.bit_length() - 1]
                w ^= low
        b = bb & occ_b
        if b:
            t = table_b[p]
            while b:
                low = b & -b
                score -= t[low.bit_length() - 1]
                b ^= low
    # Bishop pair.
    if (bishops & occ_w).bit_count() >= 2:
        score += BISHOP_PAIR[phase]
    if (bishops & occ_b).bit_count() >= 2:
        score -= BISHOP_PAIR[phase]
    # Pawn structure, blended by phase like the tables above.
    pmg, peg, open_files, half_w, half_b = pawn_structure(pawns & occ_w, pawns & occ_b)
    score += pmg * phase + peg * (MAX_PHASE - phase)
    # Rooks on open / half-open files.
    if rooks:
        rw, rb = rooks & occ_w, rooks & occ_b
        score += (ROOK_OPEN[phase] * ((rw & open_files).bit_count() - (rb & open_files).bit_count())
                  + ROOK_HALF_OPEN[phase] * ((rw & half_w).bit_count() - (rb & half_b).bit_count()))
    # King safety: middlegame only (its endgame value is 0).
    if phase:
        occ = occ_w | occ_b
        diag, ortho = bishops | queens, rooks | queens
        score += (king_safety(kings & occ_w, pawns & occ_w, chess.WHITE, knights & occ_b,
                              diag & occ_b, ortho & occ_b, queens & occ_b, occ)
                  - king_safety(kings & occ_b, pawns & occ_b, chess.BLACK, knights & occ_w,
                                diag & occ_w, ortho & occ_w, queens & occ_w, occ)) * phase
    score //= MAX_PHASE
    # Mop-up (new in v5): only in late endgames, and only under rules where it is known to help.
    if phase <= MOPUP_MAX_PHASE and MOPUP_ON[0]:
        score += mop_up(kings & occ_w, kings & occ_b,
                        material_lead(occ_w, occ_b, pawns, knights, bishops, rooks, queens))
    return score if board.turn == chess.WHITE else -score


# ---------------------------------------------------------------------------
# Search
# ---------------------------------------------------------------------------
class OutOfTime(Exception):
    pass


# ---------------------------------------------------------------------------
# Transposition table (TT)
# ---------------------------------------------------------------------------
# The same position is often reached by different move orders ("transpositions"),
# and iterative deepening searches the same positions again at every depth.
# The TT remembers what we already found out about a position, so we don't search
# it twice. Key: a hash of python-chess's _transposition_key() (pieces, side to
# move, castling rights, en-passant square; also pockets / check counts in variants).
# Value: (depth, bound, score, best_move as an int, see move_to_int).
#   EXACT: the true score (searched with an open window)
#   LOWER: score is at least this (a beta cut-off happened)
#   UPPER: score is at most this (no move raised alpha)
# It is a module-level global, so it survives between moves of the same game.
EXACT, LOWER, UPPER = 0, 1, 2
TT = {}
TT_MAX_ENTRIES = 300_000      # emptied between moves when bigger; stays below Python's dict resize at ~349k entries
_tt_variant = None            # which rule variant the table belongs to


def move_to_int(m):
    """Store moves in the TT as plain ints, not Move objects. A tuple of ints is
    ignored by Python's garbage collector; with Move objects inside, the collector
    had to walk the whole table now and then, which paused the search for up to
    0.2 s (enough to lose on time). It also uses less memory."""
    return m.from_square | (m.to_square << 6) | ((m.promotion or 0) << 12) | ((m.drop or 0) << 15)


def int_to_move(code):
    return chess.Move(code & 63, (code >> 6) & 63, (code >> 12) & 7 or None, (code >> 15) & 7 or None)


def score_to_tt(score, ply):
    """Mate scores count plies from the ROOT. In the table they must count from this
    position instead (it can be reached at a different ply later), so remove the ply."""
    if score > MATE_BOUND:
        return score + ply
    if score < -MATE_BOUND:
        return score - ply
    return score


def score_from_tt(score, ply):
    """Inverse of score_to_tt: turn 'mate in N from here' back into 'mate in N + ply from root'."""
    if score > MATE_BOUND:
        return score - ply
    if score < -MATE_BOUND:
        return score + ply
    return score


# ---------------------------------------------------------------------------
# Search settings (new in v4). Each feature was added on its own and kept only
# if it won a 50-game match against the version before it (results in PLAN.md).
# ---------------------------------------------------------------------------
LMR_AFTER = 3                        # late move reductions: the first 3 moves are never reduced
LMR_MIN_DEPTH = 4                    # ... and only with at least 4 plies left
FUTILITY_MARGIN = [0, 150, 300]      # by depth left (centipawns): about 1.5 and 3 pawns
DELTA_MARGIN = 200                   # 2 pawns of slack on top of the captured piece
# DELTA_GAIN (value of a captured piece) is built from the piece values in init_eval().

# Rules under which futility and delta pruning are safe. They assume that only a
# capture (worth about the captured piece) or a check can change the score a lot in
# one move. That is false in king of the hill (a quiet king move can win), atomic
# (a capture also blows up the neighbours), crazyhouse (captured pieces come back),
# three-check (any check is a step towards winning) and antichess (the aim is to
# lose pieces): so standard (Chess960) rules only. An unknown variant, such as the
# finals rule change, is excluded too until we have looked at its rules.
PRUNING_VARIANTS = {"chess"}

# Most-valuable-victim / least-valuable-attacker ordering values.
ORDER_VALUE = [0, 1, 3, 3, 5, 9, 20]


class Searcher:
    def __init__(self):
        self.nodes = 0
        self.deadline = 0.0
        self.killers = [[None, None] for _ in range(128)]
        # history[colour][from * 64 + to]: bonus for quiet moves that caused cut-offs
        self.history = [[0] * 4096, [0] * 4096]
        self.game_keys = set()    # keys of the positions played so far in this game (see set_game)
        self.path = []            # keys of the positions on the line being searched
        self.root_depth = 1       # depth of the current iteration (caps the check extension)
        self.prune_ok = False     # futility / delta pruning allowed under these rules (set in set_game)
        self.contempt = 0         # score of a draw for the side to move at the root (see get_move)

    def set_game(self, board):
        """Get ready to search `board`. Remember the keys of the game's earlier
        positions, for repetition checks.
        Like python-chess's is_repetition(), go back only to the last irreversible
        move (capture, pawn move, ...): older positions can never come back."""
        # Is pruning safe under these rules? (see PRUNING_VARIANTS)
        self.prune_ok = board.uci_variant in PRUNING_VARIANTS
        b = board.copy()
        self.game_keys.add(hash(b._transposition_key()))       # the current (root) position
        while b.move_stack:
            m = b.pop()
            if b.is_irreversible(m):
                break
            self.game_keys.add(hash(b._transposition_key()))

    def check_time(self):
        self.nodes += 1
        if (self.nodes & 63) == 0 and time.perf_counter() > self.deadline:
            raise OutOfTime

    # -- game-over handling, delegated to python-chess so rule changes just work --
    def draw_score(self, ply):
        """Score of a draw for the side to move at this ply. At the root (even plies)
        it is self.contempt; for the opponent (odd plies) the opposite."""
        return self.contempt if ply % 2 == 0 else -self.contempt

    def terminal_score(self, board, ply):
        outcome = board.outcome()
        if outcome is None or outcome.winner is None:
            return self.draw_score(ply)
        return (MATE - ply) if outcome.winner == board.turn else -(MATE - ply)

    def order(self, board, moves, ply, first=None):
        """
        Sort moves so the most promising come first; alpha-beta prunes far more
        when the best move is searched early. Priority (higher key = earlier):
          1. `first`: the best move the transposition table remembers for this position
          2. promotions, then captures by MVV-LVA (most valuable victim, least valuable attacker)
          3. killer moves: quiet moves that caused a cut-off at the same ply elsewhere
          4. other quiet moves, by their history score (how often they caused cut-offs)
        """
        killer1, killer2 = self.killers[ply] if ply < 128 else (None, None)
        history = self.history[board.turn]
        them = board.occupied_co[not board.turn]
        ep_square = board.ep_square
        piece_type_at = board.piece_type_at
        keys = []
        for m in moves:
            if m == first:
                keys.append(10_000_000)
                continue
            to = m.to_square
            k = 0
            if m.promotion:
                k = 8_000_000 + ORDER_VALUE[m.promotion] * 10
            # Same test as board.is_capture(m), done inline because this is a hot loop.
            if BB_SQUARES[to] & them or (to == ep_square and board.is_en_passant(m)):
                victim = piece_type_at(to) or PAWN                  # en passant -> pawn
                attacker = piece_type_at(m.from_square) or PAWN
                k += 1_000_000 + ORDER_VALUE[victim] * 10 - ORDER_VALUE[attacker]
            elif m == killer1 or m == killer2:
                k += 500_000
            else:
                k += history[m.from_square * 64 + to]
            keys.append(k)
        # Stable sort by key, best first (equal keys keep generation order).
        idx = sorted(range(len(moves)), key=keys.__getitem__, reverse=True)
        return [moves[i] for i in idx]

    def remember_cutoff(self, board, m, depth, ply):
        """A quiet move refuted the opponent's last move: remember it as a killer
        for this ply and raise its history score (deeper searches count more)."""
        if ply < 128:
            k = self.killers[ply]
            if k[0] != m:
                k[1] = k[0]
                k[0] = m
        h = self.history[board.turn]
        i = m.from_square * 64 + m.to_square
        h[i] += depth * depth
        if h[i] > 400_000:                       # keep below the killer bonus
            for j in range(4096):
                h[j] //= 2

    def quiesce(self, board, alpha, beta, ply, qdepth):
        self.check_time()
        if board.is_variant_end():
            return self.terminal_score(board, ply)
        in_check = board.is_check()
        if in_check:
            moves = list(board.legal_moves)        # must answer the check
            if not moves:
                return self.terminal_score(board, ply)
            best = -INF
        else:
            stand = evaluate(board)
            if stand >= beta or qdepth <= 0:
                return stand
            if stand > alpha:
                alpha = stand
            best = stand
            moves = list(board.generate_legal_captures())
            if not moves:
                if not any(True for _ in board.legal_moves):
                    return self.terminal_score(board, ply)   # stalemate (or a variant ending)
                return stand
        if qdepth <= 0:
            return evaluate(board)
        # DELTA PRUNING (not in check, standard rules only): even winning the captured
        # piece for free plus a safety margin cannot lift the score up to alpha, so this
        # capture cannot change the result here. Why it is safe: a capture gains at most
        # the captured piece; the 2-pawn margin covers positional changes. When it is
        # risky: a capture that also sets up mate or wins more later is pruned, and under
        # rules where a capture gains more (atomic explosions, crazyhouse drops) the
        # bound is wrong, hence standard rules only. Promotions are never pruned
        # (they gain a queen), and nothing is pruned when alpha is a mate score.
        delta = self.prune_ok and not in_check and -MATE_BOUND < alpha < MATE_BOUND
        piece_type_at = board.piece_type_at
        for m in self.order(board, moves, ply):
            if delta and not m.promotion:
                victim = piece_type_at(m.to_square) or PAWN          # en passant -> pawn
                if stand + DELTA_GAIN[victim] + DELTA_MARGIN <= alpha:
                    continue
            board.push(m)
            score = -self.quiesce(board, -beta, -alpha, ply + 1, qdepth - 1)
            board.pop()
            if score > best:
                best = score
                if score > alpha:
                    alpha = score
                    if score >= beta:
                        break
        return best

    def negamax(self, board, depth, alpha, beta, ply):
        """Score of `board` for the side to move, searched `depth` plies deep.
        Fail-soft alpha-beta: the result can lie outside (alpha, beta), and then it is
        only a bound (>= beta: "at least this", <= alpha: "at most this")."""
        self.check_time()
        # Draws by the 50-move rule, or by repetition: inside the search a single
        # repetition already counts as a draw (if repeating is good for one side, it
        # can repeat again). A position repeats if its key is one we saw earlier in
        # the game (self.game_keys) or earlier on the line we are searching (self.path).
        # This replaces board.is_repetition(2), which re-scans the whole game every call.
        key = None
        if ply > 0:
            if board.halfmove_clock >= 100:
                return self.draw_score(ply)
            if board.halfmove_clock >= 4:
                key = hash(board._transposition_key())
                if key in self.game_keys or key in self.path:
                    return self.draw_score(ply)
        if board.is_variant_end():
            return self.terminal_score(board, ply)
        in_check = board.is_check()
        # CHECK EXTENSION: a position in check is searched one ply deeper. A check
        # forces the reply, so the line is narrow (cheap to extend) and often tactical:
        # without the extension a mate or a won piece can sit just past the search
        # horizon. Cap: only while ply < 2 x the iteration's depth, so an endless series
        # of checks cannot make the search explode (each check line can at most double
        # in length). In v2 (depth 3) this lost; with v4's pruning freeing time it won.
        if in_check and ply < 2 * self.root_depth:
            depth += 1
        if depth <= 0:
            # Quiescence handles checkmate itself when in check; otherwise check
            # for stalemate here (no legal move at all).
            if not in_check and not any(True for _ in board.legal_moves):
                return self.terminal_score(board, ply)
            return self.quiesce(board, alpha, beta, ply, 8)

        # --- Transposition table probe ---
        if key is None:
            key = hash(board._transposition_key())
        entry = TT.get(key)
        tt_move = None
        if entry is not None:
            e_depth, e_bound, e_score, tt_code = entry
            if tt_code is not None:
                tt_move = int_to_move(tt_code)
            if e_depth >= depth:
                # The stored result came from a search at least as deep as this one: reuse it.
                e_score = score_from_tt(e_score, ply)
                if e_bound == EXACT:
                    return e_score
                if e_bound == LOWER and e_score >= beta:
                    return e_score
                if e_bound == UPPER and e_score <= alpha:
                    return e_score

        moves = list(board.legal_moves)
        if not moves:
            return self.terminal_score(board, ply)

        # Static evaluation, needed for futility pruning. Not when in check: then the
        # static evaluation means little (the side to move may be getting mated).
        static_eval = None
        if self.prune_ok and not in_check and depth <= 2:
            static_eval = evaluate(board)

        # --- FUTILITY PRUNING (decided here, applied per move below) ---
        # Close to the leaves (1-2 plies left), if the static evaluation plus a generous
        # margin (1.5 pawns at depth 1, 3 at depth 2) is still <= alpha, a quiet move is
        # very unlikely to raise the score that much in so few plies, so quiet moves are
        # skipped. Captures, promotions and checks are still searched: they are the moves
        # that CAN change the score a lot. The first move is always searched.
        # Why it is safe enough: the score of a quiet position rarely jumps by more than
        # the margin in 1-2 plies. When it is risky: quiet moves that set up a big threat
        # (a fork next move) are missed near the leaves; the margin limits how often.
        # Never in check, never when alpha is a mate score, standard rules only.
        futile = (static_eval is not None and -MATE_BOUND < alpha < MATE_BOUND
                  and static_eval + FUTILITY_MARGIN[depth] <= alpha)

        alpha_orig = alpha
        best = -INF
        best_move = None
        killers = self.killers[ply] if ply < 128 else (None, None)
        them = board.occupied_co[not board.turn]
        ep_square = board.ep_square
        searched = 0
        self.path.append(key)                    # this position is now on the searched line
        for m in self.order(board, moves, ply, tt_move):
            # Quiet = not a capture (en passant counts as one) and not a promotion.
            to = m.to_square
            quiet = not (BB_SQUARES[to] & them or m.promotion
                         or (to == ep_square and board.is_en_passant(m)))
            board.push(m)
            if searched == 0:
                # The first move (usually the TT / best move) is always searched in full.
                score = -self.negamax(board, depth - 1, -beta, -alpha, ply + 1)
            else:
                # Futility pruning: skip a quiet move unless it gives check.
                # (board.is_check() after the move = "did this move give check?";
                # it costs time, so it is only asked when the answer matters.)
                if futile and quiet and not board.is_check():
                    board.pop()
                    continue
                # --- LATE MOVE REDUCTIONS (LMR) ---
                # Moves are ordered best-first, so a quiet move that comes late in the
                # list is rarely the best one. Search it 1 ply less deep. If the
                # shallow search says it beats alpha after all, search it again at
                # full depth, so a good move is only delayed, not lost. Not used for
                # captures, promotions, checks, killers, or when we are in check:
                # those are the moves most likely to matter. Only with >= 4 plies left:
                # at 3 the reduced search would be little more than a quiescence search
                # (tested: reducing from depth 3 scored 38%).
                reduction = 0
                if (depth >= LMR_MIN_DEPTH and searched >= LMR_AFTER and quiet
                        and not in_check and m != killers[0] and m != killers[1]
                        and not board.is_check()):
                    reduction = 1
                score = -self.negamax(board, depth - 1 - reduction, -beta, -alpha, ply + 1)
                if reduction and score > alpha:
                    score = -self.negamax(board, depth - 1, -beta, -alpha, ply + 1)
            board.pop()
            searched += 1
            if score > best:
                best = score
                best_move = m
                if score > alpha:
                    alpha = score
                    if score >= beta:
                        if quiet:
                            self.remember_cutoff(board, m, depth, ply)
                        break
        self.path.pop()

        # --- Transposition table store ---
        if best >= beta:
            bound = LOWER
        elif best > alpha_orig:
            bound = EXACT
        else:
            bound = UPPER
        TT[key] = (depth, bound, score_to_tt(best, ply), move_to_int(best_move))
        return best

    def root(self, board, depth, moves):
        """Search every root move; returns (best_score, moves sorted best-first).
        While it runs, self.root_best holds the best move this iteration has fully
        searched so far, so an iteration cut off by the clock is not wasted."""
        self.path = []
        self.root_best = None
        self.root_depth = depth
        scored = []
        best = -INF
        for m in moves:
            board.push(m)
            try:
                score = -self.negamax(board, depth - 1, -INF, -best, 1)
            finally:
                board.pop()
            scored.append((score, m))
            if score > best:
                best = score
                self.root_best = m
        scored.sort(key=lambda x: -x[0])
        return best, [m for _, m in scored]


# TIME USE (v5). Hard stop: TIME_HARD of the limit, and at least TIME_MARGIN seconds
# before it (at 0.25 s: 0.1875 s). v5/v6b used 80%; v7 is back at 75% for a bigger
# margin on a slower arena PC (the fast engine loses almost no depth by it).
TIME_HARD = 0.75
TIME_MARGIN = 0.05
# Start a new depth only if this fraction of its predicted time still fits in the budget.
# (v2 used 0.5, v3/v4 0.4; v5 FRAC_START, so a new depth is started more often.)
# If the best move CHANGED in the last depth, the position is unclear and one more
# depth is worth more, so the bar is lower still (FRAC_UNSTABLE).
TIME_START_FRACTION = 0.25
TIME_START_UNSTABLE = 0.15

# Draw contempt (new in v5): with a lead of more than CONTEMPT_LEAD centipawns at the
# root, a draw counts as -CONTEMPT for us (a fifth of a pawn).
CONTEMPT_LEAD = 150
CONTEMPT = 20

LAST_INFO = {}   # depth / nodes of the last search, for our testing tools only


def slow_get_move(board, time_limit):
    """The v5 engine (python-chess board): used for every rule set other than standard
    Chess960, and as the safety net of the fast engine (see get_move at the end)."""
    start = time.perf_counter()
    moves = list(board.legal_moves)
    if len(moves) == 1:
        return moves[0]
    best_move = moves[0]
    stack_size = len(board.move_stack)
    try:
        # Empty the TT if the rules changed (the same key can mean a different game
        # under other rules) or if it has grown too big for the memory limit.
        global _tt_variant
        variant = (type(board), board.uci_variant)
        if variant != _tt_variant or len(TT) > TT_MAX_ENTRIES:
            TT.clear()
            _tt_variant = variant
        # Hard stop well inside the limit (the arena PC may be slower than ours):
        # 75% of the limit, and always at least 50 ms before it (at 0.25 s: 0.1875 s).
        budget = max(0.02, min(time_limit * TIME_HARD, time_limit - TIME_MARGIN))
        s = Searcher()
        s.deadline = start + budget
        s.set_game(board)
        # Mop-up evaluation only under standard rules (an unknown rule, such as the
        # finals' change, may make driving the king to the edge pointless or harmful).
        MOPUP_ON[0] = s.prune_ok
        # DRAW CONTEMPT (new in v5): when we are clearly ahead, a repetition, 50-move
        # draw or stalemate is scored slightly below 0 for us, so the search prefers
        # any other move that keeps the advantage instead of drifting into a draw.
        # When we are not clearly ahead, a draw is worth exactly 0 as before.
        if s.prune_ok and evaluate(board) > CONTEMPT_LEAD:
            s.contempt = -CONTEMPT
        ordered = s.order(board, moves, 0)
        best_move = ordered[0]
        depth = 1
        prev_iter_time = 0.0
        prev_best = None
        while depth < 64:
            iter_start = time.perf_counter()
            try:
                score, ordered = s.root(board, depth, ordered)
            except OutOfTime:
                # The clock ran out in the middle of this depth. The previous best move is
                # always searched first, and a later move only replaces root_best if it
                # scored better at this greater depth. So root_best is never worse than
                # the previous best: play it (often it is the same move).
                if s.root_best is not None:
                    best_move = s.root_best
                break
            changed = prev_best is not None and ordered[0] != prev_best
            prev_best = best_move = ordered[0]
            LAST_INFO.update(depth=depth, nodes=s.nodes)
            if abs(score) > MATE_BOUND:          # forced mate found, no need to look deeper
                break
            # Should we start the next depth? Each depth takes a few times longer than
            # the one before ("growth"; measured from the last two depths). Start it only
            # if TIME_START_FRACTION (25%; 15% if the best move just changed) of its
            # predicted time still fits. (v4 used 40%: enough to search most of the first
            # (best) root move, which takes about half of the whole iteration.) A started
            # depth that the clock stops early is not wasted: root_best still lets an
            # improved move be played (see above). A best move that changed means the
            # position is unclear, so one more depth is worth more there.
            now = time.perf_counter()
            iter_time = now - iter_start
            growth = 4.0
            if prev_iter_time > 0.001:
                growth = min(8.0, max(2.0, iter_time / prev_iter_time))
            fraction = TIME_START_UNSTABLE if changed else TIME_START_FRACTION
            if (now - start) + iter_time * growth * fraction > budget:
                break
            prev_iter_time = iter_time
            depth += 1
    except Exception:
        pass                                     # never crash: fall back to the best move so far
    # A search interrupted by the clock leaves its moves on the board: take them back.
    try:
        while len(board.move_stack) > stack_size:
            board.pop()
        # Tell Python's garbage collector that everything alive now (mainly the big
        # TT) is permanent, so its periodic full scans don't pause the next search.
        gc.freeze()
    except Exception:
        pass
    return best_move



# ===========================================================================
# v6: the FAST ENGINE - our own board and move generator (standard Chess960 only)
# ===========================================================================
# Same search and evaluation as v5 above, but on our own board instead of
# python-chess's, because python-chess spends most of v5's time on things we do
# not need (Move objects, a full board copy per push, generic rule hooks):
#   * BITBOARDS: one Python int per piece type and colour; bit s is set if that
#     piece stands on square s (a1 = 0, b1 = 1, ..., h8 = 63). Plus a 64-entry
#     list `sq` (which piece is on a square) for fast lookups.
#   * MOVES are plain ints: from | to << 6 | promotion << 12 | kind << 15.
#   * MAKE / UNMAKE change the board in place and undo it from a small stack,
#     updating the Zobrist key and the material + piece-square score as they go,
#     so evaluate() no longer loops over all pieces.
#   * PSEUDO-LEGAL generation (moves that follow the piece rules but may leave the
#     own king in check); a move is legal if, after making it, our king is not
#     attacked. This is cheap because most moves cannot expose the king at all.
# It is only used for type(board) is chess.Board under standard rules. Any other
# board (the finals' rule change, test variants) goes to slow_get_move(), and so
# does any surprise: get_move() checks the move against python-chess's legal moves
# and falls back to v5 on an illegal move or an exception (see the end of the file).
# Checked against python-chess with perft on 2,000+ positions (tools/perft_check.py).

WHITE_, BLACK_ = 1, 0          # colour index, as in python-chess (WHITE = True = 1)
FULL = (1 << 64) - 1
# Piece code = piece type | colour << 3: black pawn 1 .. king 6, white pawn 9 .. king 14.
# Move kinds (bits 15-16 of a move):
DOUBLE_PUSH, EN_PASSANT, CASTLE = 1, 2, 3
RANK_1, RANK_8 = 0xFF, 0xFF << 56
BACK_RANK = [RANK_8, RANK_1]           # [colour]: its own back rank
FILE_A, FILE_H = 0x0101010101010101, 0x8080808080808080
DARK_SQUARES = 0xAA55AA55AA55AA55      # a1 is dark


def _leaper_table(steps):
    """Attacks of a knight / king / pawn on every square: one step (file, rank) each."""
    table = [0] * 64
    for s in range(64):
        f, r = s & 7, s >> 3
        for df, dr in steps:
            if 0 <= f + df < 8 and 0 <= r + dr < 8:
                table[s] |= 1 << (s + df + 8 * dr)
    return table


KNIGHT_ATT = _leaper_table(((1, 2), (2, 1), (2, -1), (1, -2), (-1, -2), (-2, -1), (-2, 1), (-1, 2)))
KING_ATT = _leaper_table(((1, 0), (1, 1), (0, 1), (-1, 1), (-1, 0), (-1, -1), (0, -1), (1, -1)))
PAWN_ATT = [_leaper_table(((1, -1), (-1, -1))), _leaper_table(((1, 1), (-1, 1)))]   # [colour]


def _slider_table(dirs):
    """Sliding attacks by lookup. For every square: `mask` = the squares on its lines
    that can block it, leaving out the last square of each line (a piece there blocks
    nothing behind it), and a dict from (occupied & mask) to the attacked squares, made
    by walking each direction until the first piece (which is attacked: it may be an
    enemy). Built once at start-up by trying every subset of the mask."""
    masks, tables = [0] * 64, []
    for s in range(64):
        mask = 0
        for df, dr in dirs:
            f, r = (s & 7) + df, (s >> 3) + dr
            while 0 <= f + df < 8 and 0 <= r + dr < 8:      # (f, r) is not the last square
                mask |= 1 << (f + 8 * r)
                f, r = f + df, r + dr
        table = {}
        sub = 0
        while True:                       # every subset of mask (the "carry-rippler" trick)
            att = 0
            for df, dr in dirs:
                f, r = (s & 7) + df, (s >> 3) + dr
                while 0 <= f < 8 and 0 <= r < 8:
                    att |= 1 << (f + 8 * r)
                    if sub >> (f + 8 * r) & 1:
                        break
                    f, r = f + df, r + dr
            table[sub] = att
            sub = (sub - mask) & mask
            if not sub:
                break
        masks[s] = mask
        tables.append(table)
    return masks, tables


DIAG_M, DIAG_T = _slider_table(((1, 1), (1, -1), (-1, 1), (-1, -1)))     # bishop: both diagonals
RANK_M, RANK_T = _slider_table(((1, 0), (-1, 0)))
FILE_M, FILE_T = _slider_table(((0, 1), (0, -1)))
# Queen lines from a square on an empty board: a piece that is not on one of the
# king's lines can never be pinned to it, so its moves need no legality test.
QUEEN_LINES = [DIAG_T[s][0] | RANK_T[s][0] | FILE_T[s][0] for s in range(64)]
BISHOP_EMPTY = [DIAG_T[s][0] for s in range(64)]
ROOK_EMPTY = [RANK_T[s][0] | FILE_T[s][0] for s in range(64)]

# Zobrist hashing: a random 64-bit number per (piece, square), side to move, castling
# right (by rook square) and en-passant file. A position's key is the XOR of the
# numbers of everything in it, so a move updates it with a few XORs. Fixed seed.
import random as _random
_rng = _random.Random(20261209)
Z_PIECE = [[_rng.getrandbits(64) for _ in range(64)] for _ in range(16)]
Z_WHITE = _rng.getrandbits(64)
Z_CASTLE = [_rng.getrandbits(64) for _ in range(64)]
Z_EP = [_rng.getrandbits(64) for _ in range(8)]


def castle_key(rights):
    k = 0
    while rights:
        low = rights & -rights
        rights ^= low
        k ^= Z_CASTLE[low.bit_length() - 1]
    return k


def init_fast_tables():
    """Material + piece-square values per piece CODE (signed: White +, Black -), from
    the same weights as v5's BLEND tables. PST_MG/PST_EG[code][sq]."""
    global PST_MG, PST_EG, PHASE_OF
    mg, eg = _square_tables()
    PST_MG = [[0] * 64 for _ in range(16)]
    PST_EG = [[0] * 64 for _ in range(16)]
    for p in range(1, 7):
        for s in range(64):
            PST_MG[p | 8][s] = VALUE_MG[p] + mg[p][s]
            PST_EG[p | 8][s] = VALUE_EG[p] + eg[p][s]
            PST_MG[p][s] = -(VALUE_MG[p] + mg[p][s ^ 56])        # s ^ 56: mirror the rank
            PST_EG[p][s] = -(VALUE_EG[p] + eg[p][s ^ 56])
    PHASE_OF = [PHASE_WEIGHT[c & 7] if c & 7 < 7 else 0 for c in range(16)]


init_fast_tables()


class Position:
    """Our own board. Fields: sq[64] piece codes (0 = empty); bb[16] bitboard per piece
    code; occ[colour]; turn (1 = White); castle = bitboard of the ROOK squares that still
    have castling rights (Chess960: any file); ep = en-passant target square if an enemy
    pawn could capture there, else 0; epz = its Zobrist number if that capture is LEGAL
    (python-chess's repetition rule counts en passant only when it is legal); half =
    half-move clock; key = Zobrist key; mg / eg = material + piece-square sums (White
    minus Black); phase = game-phase count (v5 PHASE_WEIGHT); ksq[colour] = king squares;
    hist = undo stack."""
    __slots__ = ("sq", "bb", "occ", "turn", "castle", "ep", "epz", "half",
                 "key", "mg", "eg", "phase", "ksq", "hist")

    @classmethod
    def from_board(cls, board):
        """Copy a python-chess board (standard rules, one king each)."""
        p = cls()
        p.sq, p.bb, p.occ = [0] * 64, [0] * 16, [0, 0]
        p.mg = p.eg = p.phase = 0
        key = 0
        for s, piece in board.piece_map().items():
            c = piece.piece_type | (int(piece.color) << 3)
            p.sq[s] = c
            p.bb[c] |= 1 << s
            p.occ[int(piece.color)] |= 1 << s
            p.mg += PST_MG[c][s]
            p.eg += PST_EG[c][s]
            p.phase += PHASE_OF[c]
            key ^= Z_PIECE[c][s]
        if p.bb[6].bit_count() != 1 or p.bb[14].bit_count() != 1:
            raise ValueError("fast engine needs exactly one king per side")
        p.ksq = [p.bb[6].bit_length() - 1, p.bb[14].bit_length() - 1]
        p.turn = int(board.turn)
        p.castle = board.clean_castling_rights()
        ep = board.ep_square
        p.ep = ep if ep is not None and PAWN_ATT[p.turn ^ 1][ep] & p.bb[1 | p.turn << 3] else 0
        p.epz = Z_EP[ep & 7] if board.has_legal_en_passant() else 0
        p.half = board.halfmove_clock
        p.key = key ^ (Z_WHITE if p.turn else 0) ^ castle_key(p.castle) ^ p.epz
        p.hist = []
        return p

    def attacked(self, s, by, occ):
        """Is square s attacked by colour `by`, with `occ` as the occupied squares?"""
        bb = self.bb
        b = by << 3
        if KNIGHT_ATT[s] & bb[b | 2] or PAWN_ATT[by ^ 1][s] & bb[b | 1] or KING_ATT[s] & bb[b | 6]:
            return True
        q = bb[b | 5]
        d = bb[b | 3] | q
        if d & BISHOP_EMPTY[s] and DIAG_T[s][occ & DIAG_M[s]] & d:
            return True
        o = bb[b | 4] | q
        return bool(o & ROOK_EMPTY[s] and (RANK_T[s][occ & RANK_M[s]] | FILE_T[s][occ & FILE_M[s]]) & o)

    def in_check(self):
        t = self.turn
        return self.attacked(self.ksq[t], t ^ 1, self.occ[0] | self.occ[1])

    def gen(self, captures_only):
        """Pseudo-legal moves (all, or captures + en passant only, like python-chess's
        generate_legal_captures: non-capturing promotions are not included)."""
        us = self.turn
        bb, occ = self.bb, self.occ
        mine, theirs = occ[us], occ[us ^ 1]
        allp = mine | theirs
        target = theirs if captures_only else FULL ^ mine
        out = []
        add = out.append
        b = us << 3
        # Knights, bishops + queens, rooks + queens (sliders by lookup), king.
        pieces = bb[b | 2]
        while pieces:
            low = pieces & -pieces
            pieces ^= low
            f = low.bit_length() - 1
            a = KNIGHT_ATT[f] & target
            while a:
                x = a & -a
                a ^= x
                add(f | (x.bit_length() - 1) << 6)
        pieces = bb[b | 3] | bb[b | 5]
        while pieces:
            low = pieces & -pieces
            pieces ^= low
            f = low.bit_length() - 1
            a = DIAG_T[f][allp & DIAG_M[f]] & target
            while a:
                x = a & -a
                a ^= x
                add(f | (x.bit_length() - 1) << 6)
        pieces = bb[b | 4] | bb[b | 5]
        while pieces:
            low = pieces & -pieces
            pieces ^= low
            f = low.bit_length() - 1
            a = (RANK_T[f][allp & RANK_M[f]] | FILE_T[f][allp & FILE_M[f]]) & target
            while a:
                x = a & -a
                a ^= x
                add(f | (x.bit_length() - 1) << 6)
        f = self.ksq[us]
        a = KING_ATT[f] & target
        while a:
            x = a & -a
            a ^= x
            add(f | (x.bit_length() - 1) << 6)
        # Pawns: shift the whole pawn bitboard one rank forward (White up, Black down).
        pawns = bb[b | 1]
        empty = FULL ^ allp
        if us:
            caps = (((pawns & ~FILE_A) << 7) & theirs, -7), (((pawns & ~FILE_H) << 9) & theirs, -9)
            promo_rank = RANK_8
        else:
            caps = (((pawns & ~FILE_A) >> 9) & theirs, 9), (((pawns & ~FILE_H) >> 7) & theirs, 7)
            promo_rank = RANK_1
        if captures_only:
            pushes = ()
        else:
            one = ((pawns << 8) if us else (pawns >> 8)) & empty
            two = ((((one & 0xFF0000) << 8) if us else ((one & 0xFF0000000000) >> 8)) & empty)
            pushes = (one, -8 if us else 8), (two, -16 if us else 16)
        for targets, back in caps + pushes:
            while targets:
                x = targets & -targets
                targets ^= x
                t = x.bit_length() - 1
                m = (t + back) | t << 6
                if x & promo_rank:
                    for pr in (QUEEN, ROOK, BISHOP, KNIGHT):
                        add(m | pr << 12)
                elif back == 16 or back == -16:
                    add(m | DOUBLE_PUSH << 15)
                else:
                    add(m)
        ep = self.ep
        if ep:
            a = PAWN_ATT[us ^ 1][ep] & pawns
            while a:
                x = a & -a
                a ^= x
                add((x.bit_length() - 1) | ep << 6 | EN_PASSANT << 15)
        # Chess960 castling, encoded as "king takes own rook" (like python-chess's
        # chess960 moves). King ends on the g/c file, rook on the f/d file. Every square
        # either piece crosses or lands on must be empty (apart from the two pieces
        # themselves), and the king must not be in check or cross an attacked square.
        # The king's landing square is tested after the move, like any king move.
        rights = self.castle & BACK_RANK[us]
        if rights and not captures_only:
            k = self.ksq[us]
            kb = 1 << k
            base = k & 56
            while rights:
                rb = rights & -rights
                rights ^= rb
                r = rb.bit_length() - 1
                kt, rt = (base + 6, base + 5) if r > k else (base + 2, base + 3)
                if (allp ^ kb ^ rb) & (_span(k, kt) | _span(r, rt)):
                    continue
                walk = (_span(k, kt) ^ (1 << kt)) | kb        # the king's squares before kt
                occ_k = allp ^ kb
                ok = True
                while walk:
                    x = walk & -walk
                    walk ^= x
                    if self.attacked(x.bit_length() - 1, us ^ 1, occ_k):
                        ok = False
                        break
                if ok:
                    add(k | r << 6 | CASTLE << 15)
        return out

    def make(self, m, in_check):
        """Play move m (pseudo-legal). Returns False if it leaves our king attacked
        (the move is illegal; the caller must still call unmake())."""
        f = m & 63
        t = (m >> 6) & 63
        kind = m >> 15
        sq, bb, occ = self.sq, self.bb, self.occ
        us = self.turn
        them = us ^ 1
        pc = sq[f]
        castle = old_castle = self.castle
        key = self.key ^ Z_WHITE ^ self.epz
        mg, eg, phase, half = self.mg, self.eg, self.phase, self.half + 1
        fb, tb = 1 << f, 1 << t
        cap = 0
        if kind == CASTLE:
            base = f & 56
            kt, rt = (base + 6, base + 5) if t > f else (base + 2, base + 3)
            rook = sq[t]
            sq[f] = sq[t] = 0
            sq[kt], sq[rt] = pc, rook
            ktb, rtb = 1 << kt, 1 << rt
            bb[pc] ^= fb ^ ktb                  # XOR also works when a piece stays put
            bb[rook] ^= tb ^ rtb
            occ[us] ^= fb ^ tb ^ ktb ^ rtb
            key ^= Z_PIECE[pc][f] ^ Z_PIECE[pc][kt] ^ Z_PIECE[rook][t] ^ Z_PIECE[rook][rt]
            mg += PST_MG[pc][kt] - PST_MG[pc][f] + PST_MG[rook][rt] - PST_MG[rook][t]
            eg += PST_EG[pc][kt] - PST_EG[pc][f] + PST_EG[rook][rt] - PST_EG[rook][t]
            self.ksq[us] = kt
            castle &= ~BACK_RANK[us]
            ep = epz = 0
        else:
            cs = t ^ 8 if kind == EN_PASSANT else t        # en passant: the pawn behind t
            cap = sq[cs]
            if cap:
                cb = 1 << cs
                bb[cap] ^= cb
                occ[them] ^= cb
                sq[cs] = 0
                key ^= Z_PIECE[cap][cs]
                mg -= PST_MG[cap][cs]
                eg -= PST_EG[cap][cs]
                phase -= PHASE_OF[cap]
                castle &= ~cb                   # a captured rook loses its castling right
                half = 0
            promo = (m >> 12) & 7
            new = promo | us << 3 if promo else pc
            sq[f] = 0
            sq[t] = new
            bb[pc] ^= fb
            bb[new] ^= tb
            occ[us] ^= fb | tb
            key ^= Z_PIECE[pc][f] ^ Z_PIECE[new][t]
            mg += PST_MG[new][t] - PST_MG[pc][f]
            eg += PST_EG[new][t] - PST_EG[pc][f]
            if promo:
                phase += PHASE_OF[new]
            ptype = pc & 7
            if ptype == PAWN:
                half = 0
            elif ptype == KING:
                self.ksq[us] = t
                castle &= ~BACK_RANK[us]
            castle &= ~fb                       # a rook leaving its square loses its right
            ep = epz = 0
            if kind == DOUBLE_PUSH:
                e = t ^ 8
                if PAWN_ATT[us][e] & bb[1 | them << 3]:
                    ep = e
                    if self._ep_legal(e, t, them):
                        epz = Z_EP[e & 7]
        if castle != old_castle:
            key ^= castle_key(castle ^ old_castle)
        self.hist.append((m, cap, old_castle, self.ep, self.epz, self.half, self.key,
                          self.mg, self.eg, self.phase))
        self.castle, self.ep, self.epz, self.half = castle, ep, epz, half
        self.key = key ^ epz
        self.mg, self.eg, self.phase = mg, eg, phase
        self.turn = them
        # Legality: only moves that could expose our king need the attack test: king
        # moves (and castling), en passant (two pawns leave a rank), any move while in
        # check, and moves of a piece standing on one of the king's lines (a pin).
        k = self.ksq[us]
        if in_check or kind >= EN_PASSANT or pc & 7 == KING or QUEEN_LINES[k] & fb:
            return not self.attacked(k, them, occ[0] | occ[1])
        return True

    def _ep_legal(self, e, t, capturer):
        """After a double push to t: can a `capturer` pawn legally take en passant on e?
        (Make the capture on a copy of the occupancy and test the capturer's king.)"""
        bb = self.bb
        pawns = PAWN_ATT[capturer ^ 1][e] & bb[1 | capturer << 3]
        occ = self.occ[0] | self.occ[1]
        k = self.ksq[capturer]
        pusher_pawns = bb[1 | (capturer ^ 1) << 3]
        while pawns:
            x = pawns & -pawns
            pawns ^= x
            o = occ ^ x ^ (1 << t) ^ (1 << e)
            bb[1 | (capturer ^ 1) << 3] = pusher_pawns ^ (1 << t)     # the taken pawn is gone
            safe = not self.attacked(k, capturer ^ 1, o)
            bb[1 | (capturer ^ 1) << 3] = pusher_pawns
            if safe:
                return True
        return False

    def unmake(self):
        m, cap, castle, ep, epz, half, key, mg, eg, phase = self.hist.pop()
        self.castle, self.ep, self.epz, self.half = castle, ep, epz, half
        self.key, self.mg, self.eg, self.phase = key, mg, eg, phase
        us = self.turn ^ 1
        self.turn = us
        f = m & 63
        t = (m >> 6) & 63
        kind = m >> 15
        sq, bb, occ = self.sq, self.bb, self.occ
        fb, tb = 1 << f, 1 << t
        if kind == CASTLE:
            base = f & 56
            kt, rt = (base + 6, base + 5) if t > f else (base + 2, base + 3)
            pc, rook = sq[kt], sq[rt]
            sq[kt] = sq[rt] = 0
            sq[f], sq[t] = pc, rook
            ktb, rtb = 1 << kt, 1 << rt
            bb[pc] ^= fb ^ ktb
            bb[rook] ^= tb ^ rtb
            occ[us] ^= fb ^ tb ^ ktb ^ rtb
            self.ksq[us] = f
            return
        new = sq[t]
        pc = 1 | us << 3 if (m >> 12) & 7 else new
        bb[new] ^= tb
        bb[pc] ^= fb
        sq[t] = 0
        sq[f] = pc
        occ[us] ^= fb | tb
        if pc & 7 == KING:
            self.ksq[us] = f
        if cap:
            cs = t ^ 8 if kind == EN_PASSANT else t
            sq[cs] = cap
            bb[cap] ^= 1 << cs
            occ[us ^ 1] ^= 1 << cs

    def insufficient_material(self):
        """python-chess's is_insufficient_material(): neither side can ever mate.
        A side cannot mate with a bare king; with king + one knight if the other side
        has nothing but a king and queens; with bishops only if every bishop on the
        board stands on one square colour and there are no pawns or knights."""
        bb, occ = self.bb, self.occ
        if bb[1] | bb[9] | bb[4] | bb[12] | bb[5] | bb[13]:
            return False                     # pawns, rooks or queens: never insufficient
        knights, bishops = bb[2] | bb[10], bb[3] | bb[11]
        for c in (0, 1):
            if occ[c] & knights:
                if occ[c].bit_count() > 2 or occ[c ^ 1] & ~(bb[6] | bb[14] | bb[5] | bb[13]):
                    return False
            elif occ[c] & bishops:
                if knights or (bishops & DARK_SQUARES and bishops & ~DARK_SQUARES):
                    return False
        return True

    def plausible(self, m):
        """Sanity test for a move from the TT before it is made without being generated
        (only a Zobrist key collision could make it wrong): our piece on its from-square,
        not our own piece on its to-square (castling: our king and a rook with a right)."""
        f, t = m & 63, (m >> 6) & 63
        pc, us = self.sq[f], self.turn
        if not pc or pc >> 3 != us:
            return False
        kind = m >> 15
        if kind == CASTLE:
            return pc & 7 == KING and self.sq[t] == ROOK | us << 3 and bool(self.castle & 1 << t)
        if kind == EN_PASSANT:
            return t == self.ep and pc & 7 == PAWN
        return not (self.sq[t] and self.sq[t] >> 3 == us)

    def has_legal_move(self, in_check):
        """Is there any legal move? (Used for the stalemate test at every leaf, so it
        tries cheap sure cases first: a king step to an unattacked square, or a knight,
        bishop, rook or queen that is not on a king line (so not pinned) with somewhere
        to go. Otherwise, and always when in check, it tries every move.)"""
        us = self.turn
        bb, occ = self.bb, self.occ
        mine = occ[us]
        allp = mine | occ[us ^ 1]
        k = self.ksq[us]
        a = KING_ATT[k] & ~mine
        no_king = allp ^ (1 << k)
        while a:
            x = a & -a
            a ^= x
            if not self.attacked(x.bit_length() - 1, us ^ 1, no_king):
                return True
        if not in_check:
            free = FULL ^ mine
            b = us << 3
            pieces = bb[b | 2] & ~QUEEN_LINES[k]
            while pieces:
                low = pieces & -pieces
                pieces ^= low
                if KNIGHT_ATT[low.bit_length() - 1] & free:
                    return True
            pieces = (bb[b | 3] | bb[b | 5]) & ~QUEEN_LINES[k]
            while pieces:
                low = pieces & -pieces
                pieces ^= low
                f = low.bit_length() - 1
                if DIAG_T[f][allp & DIAG_M[f]] & free:
                    return True
            pieces = (bb[b | 4] | bb[b | 5]) & ~QUEEN_LINES[k]
            while pieces:
                low = pieces & -pieces
                pieces ^= low
                f = low.bit_length() - 1
                if (RANK_T[f][allp & RANK_M[f]] | FILE_T[f][allp & FILE_M[f]]) & free:
                    return True
        for m in self.gen(False):
            ok = self.make(m, in_check)
            self.unmake()
            if ok:
                return True
        return False

    def legal_moves(self):
        in_check = self.in_check()
        out = []
        for m in self.gen(False):
            if self.make(m, in_check):
                out.append(m)
            self.unmake()
        return out


def _span(a, b):
    """Squares from a to b on one rank, both included."""
    if a > b:
        a, b = b, a
    return (1 << (b + 1)) - (1 << a)


EVAL_CACHE = {}               # Zobrist key -> fast_evaluate() score
EVAL_CACHE_MAX = 170_000      # about 20 MB; emptied when full (below the dict resize at ~174k entries)


def fast_evaluate(pos):
    """Exactly v5's evaluate() (same score), on our own board. Material and
    piece-square values come from the running sums pos.mg / pos.eg. Scores are cached
    by Zobrist key: iterative deepening reaches the same leaves again at every depth."""
    score = EVAL_CACHE.get(pos.key)
    if score is None:
        score = _evaluate(pos)
        if len(EVAL_CACHE) >= EVAL_CACHE_MAX:
            EVAL_CACHE.clear()
        EVAL_CACHE[pos.key] = score
    return score


def _evaluate(pos):
    bb = pos.bb
    phase = pos.phase
    if phase > MAX_PHASE:
        phase = MAX_PHASE
    score = pos.mg * phase + pos.eg * (MAX_PHASE - phase)
    if bb[11].bit_count() >= 2:
        score += BISHOP_PAIR[phase]
    if bb[3].bit_count() >= 2:
        score -= BISHOP_PAIR[phase]
    wp, bp = bb[9], bb[1]
    pmg, peg, open_files, half_w, half_b = pawn_structure(wp, bp)
    score += pmg * phase + peg * (MAX_PHASE - phase)
    rw, rb = bb[12], bb[4]
    if rw | rb:
        score += (ROOK_OPEN[phase] * ((rw & open_files).bit_count() - (rb & open_files).bit_count())
                  + ROOK_HALF_OPEN[phase] * ((rw & half_w).bit_count() - (rb & half_b).bit_count()))
    if phase:
        occ = pos.occ[0] | pos.occ[1]
        score += (king_safety(bb[14], wp, chess.WHITE, bb[2], bb[3] | bb[5], bb[4] | bb[5], bb[5], occ)
                  - king_safety(bb[6], bp, chess.BLACK, bb[10], bb[11] | bb[13], bb[12] | bb[13],
                                bb[13], occ)) * phase
    score //= MAX_PHASE
    if phase <= MOPUP_MAX_PHASE and MOPUP_ON[0]:
        lead = 0
        for p in range(1, 6):
            lead += MOPUP_UNITS[p] * (bb[p | 8].bit_count() - bb[p].bit_count())
        score += mop_up(bb[14], bb[6], lead)
    return score if pos.turn else -score


FAST_TT = {}                  # the fast engine's own TT (Zobrist keys), same entries as TT
FAST_TT_MAX = 300_000         # emptied between moves when bigger, so one move never pushes it past ~349k entries,
                              # where Python would resize the dict in one 7-25 ms step mid-search


class FastSearcher:
    """v5's Searcher, move for move, on a Position: same ordering, extensions,
    reductions, pruning and draw rules. Comments in Searcher explain each step.
    One change: the TT move is tried before the other moves are generated (see
    staged_moves); `staged = False` restores v5's exact order, for testing."""
    staged = True
    v6_rules = True     # also score insufficient material and mate-on-move-100 correctly

    def __init__(self):
        self.nodes = 0
        self.deadline = 0.0
        self.killers = [[0, 0] for _ in range(128)]
        self.history = [[0] * 4096, [0] * 4096]
        self.game_keys = set()
        self.path = []
        self.root_depth = 1
        self.contempt = 0
        self.root_best = None

    def set_game(self, board):
        """Keys of the game's earlier positions (back to the last irreversible move),
        computed from python-chess's own history, for repetition checks."""
        b = board.copy()
        self.game_keys.add(Position.from_board(b).key)
        while b.move_stack:
            m = b.pop()
            if b.is_irreversible(m):
                break
            self.game_keys.add(Position.from_board(b).key)

    def check_time(self):
        self.nodes += 1
        if (self.nodes & 63) == 0 and time.perf_counter() > self.deadline:
            raise OutOfTime

    def draw_score(self, ply):
        return self.contempt if ply % 2 == 0 else -self.contempt

    def terminal_score(self, in_check, ply):
        """No legal move: checkmate if in check, else stalemate (a draw)."""
        return -(MATE - ply) if in_check else self.draw_score(ply)

    def order(self, pos, moves, ply, first=None):
        """Same priorities as Searcher.order."""
        killer1, killer2 = self.killers[ply] if ply < 128 else (0, 0)
        history = self.history[pos.turn]
        them = pos.occ[pos.turn ^ 1]
        sq = pos.sq
        keys = []
        for m in moves:
            if m == first:
                keys.append(10_000_000)
                continue
            to = (m >> 6) & 63
            k = 0
            promo = (m >> 12) & 7
            if promo:
                k = 8_000_000 + ORDER_VALUE[promo] * 10
            if 1 << to & them or m >> 15 == EN_PASSANT:
                k += (1_000_000 + ORDER_VALUE[sq[to] & 7 or PAWN] * 10
                      - ORDER_VALUE[sq[m & 63] & 7])
            elif m == killer1 or m == killer2:
                k += 500_000
            else:
                k += history[m & 4095]          # from + 64 * to (v5 used from * 64 + to)
            keys.append(k)
        idx = sorted(range(len(moves)), key=keys.__getitem__, reverse=True)
        return [moves[i] for i in idx]

    def staged_moves(self, pos, ply, tt_move):
        """The moves of a negamax node in order() order, made lazily: the TT move comes
        first anyway, so it is tried BEFORE the other moves are generated; if it causes
        a cut-off, generating and sorting them is skipped altogether."""
        if not self.staged:                  # v5's way (tools/equiv_check.py --canonical)
            yield from self.order(pos, pos.gen(False), ply, tt_move)
            return
        if tt_move is not None and pos.plausible(tt_move):
            yield tt_move
        # (So killers / history learned while searching the TT move already count here.)
        for m in self.order(pos, pos.gen(False), ply):
            if m != tt_move:
                yield m

    def order_captures(self, pos, moves):
        """order() for a list of captures only (quiescence): the same keys, minus the
        killer / history cases that only quiet moves can have."""
        sq = pos.sq
        keys = []
        for m in moves:
            k = (1_000_000 + ORDER_VALUE[sq[(m >> 6) & 63] & 7 or PAWN] * 10
                 - ORDER_VALUE[sq[m & 63] & 7])
            if m >> 12 & 7:
                k += 8_000_000 + ORDER_VALUE[m >> 12 & 7] * 10
            keys.append(k)
        idx = sorted(range(len(moves)), key=keys.__getitem__, reverse=True)
        return [moves[i] for i in idx]

    def remember_cutoff(self, turn, m, depth, ply):
        if ply < 128:
            k = self.killers[ply]
            if k[0] != m:
                k[1] = k[0]
                k[0] = m
        h = self.history[turn]
        i = m & 4095
        h[i] += depth * depth
        if h[i] > 400_000:
            for j in range(4096):
                h[j] //= 2

    def quiesce(self, pos, alpha, beta, ply, qdepth):
        self.check_time()
        in_check = pos.in_check()
        if in_check:
            moves = pos.gen(False)
            best = stand = -INF
            if qdepth <= 0:
                return fast_evaluate(pos) if pos.has_legal_move(True) else self.terminal_score(True, ply)
        else:
            stand = fast_evaluate(pos)
            if stand >= beta or qdepth <= 0:
                return stand
            if stand > alpha:
                alpha = stand
            best = stand
            moves = pos.gen(True)
        delta = not in_check and -MATE_BOUND < alpha < MATE_BOUND
        sq = pos.sq
        king = pos.ksq[pos.turn]
        legal = False
        for m in (self.order(pos, moves, ply) if in_check else self.order_captures(pos, moves)):
            if delta and not (m >> 12) & 7:
                # DELTA PRUNING (see Searcher.quiesce).
                if stand + DELTA_GAIN[sq[(m >> 6) & 63] & 7 or PAWN] + DELTA_MARGIN <= alpha:
                    # Skipped. Note if it was surely legal (not a king move, not en
                    # passant, not on a king line), for the stalemate test below.
                    if not (sq[m & 63] & 7 == KING or m >> 15 or QUEEN_LINES[king] & 1 << (m & 63)):
                        legal = True
                    continue
            if not pos.make(m, in_check):
                pos.unmake()
                continue
            legal = True
            score = -self.quiesce(pos, -beta, -alpha, ply + 1, qdepth - 1)
            pos.unmake()
            if score > best:
                best = score
                if score > alpha:
                    alpha = score
                    if score >= beta:
                        break
        if not legal:
            # In check with no legal move: mate. Otherwise no capture at all: v5 then
            # checks for stalemate before trusting the standing evaluation.
            if in_check or not pos.has_legal_move(False):
                return self.terminal_score(in_check, ply)
        return best

    def negamax(self, pos, depth, alpha, beta, ply):
        self.check_time()
        key = pos.key
        in_check = pos.in_check()
        if ply > 0 and self.v6_rules:
            # Draws as python-chess / the referee rule them: 50-move rule (unless this
            # is checkmate: outcome() looks at mate first), dead positions (insufficient
            # material), and repetition (one repeat is enough inside the search, as in v5).
            if pos.half >= 100 and not (in_check and not pos.has_legal_move(True)):
                return self.draw_score(ply)
            if pos.insufficient_material():
                return self.draw_score(ply)
            if pos.half >= 4 and (key in self.game_keys or key in self.path):
                return self.draw_score(ply)
        elif ply > 0:                                   # v5's rules (for tools/equiv_check.py)
            if pos.half >= 100:
                return self.draw_score(ply)
            if pos.half >= 4 and (key in self.game_keys or key in self.path):
                return self.draw_score(ply)
        if in_check and ply < 2 * self.root_depth:
            depth += 1                                   # check extension
        if depth <= 0:
            if not in_check and not pos.has_legal_move(False):
                return self.terminal_score(False, ply)
            return self.quiesce(pos, alpha, beta, ply, 8)

        entry = FAST_TT.get(key)
        tt_move = None
        if entry is not None:
            e_depth, e_bound, e_score, tt_move = entry
            if e_depth >= depth:
                e_score = score_from_tt(e_score, ply)
                if e_bound == EXACT:
                    return e_score
                if e_bound == LOWER and e_score >= beta:
                    return e_score
                if e_bound == UPPER and e_score <= alpha:
                    return e_score

        static_eval = None
        if not in_check and depth <= 2:
            static_eval = fast_evaluate(pos)
        futile = (static_eval is not None and -MATE_BOUND < alpha < MATE_BOUND
                  and static_eval + FUTILITY_MARGIN[depth] <= alpha)

        alpha_orig = alpha
        best = -INF
        best_move = None
        killers = self.killers[ply] if ply < 128 else (0, 0)
        them = pos.occ[pos.turn ^ 1]
        turn = pos.turn
        searched = 0
        self.path.append(key)
        for m in self.staged_moves(pos, ply, tt_move):
            quiet = not (1 << ((m >> 6) & 63) & them or (m >> 12) & 7 or m >> 15 == EN_PASSANT)
            if not pos.make(m, in_check):
                pos.unmake()
                continue
            if searched == 0:
                score = -self.negamax(pos, depth - 1, -beta, -alpha, ply + 1)
            else:
                if futile and quiet and not pos.in_check():
                    pos.unmake()
                    continue
                reduction = 0
                if (depth >= LMR_MIN_DEPTH and searched >= LMR_AFTER and quiet
                        and not in_check and m != killers[0] and m != killers[1]
                        and not pos.in_check()):
                    reduction = 1
                score = -self.negamax(pos, depth - 1 - reduction, -beta, -alpha, ply + 1)
                if reduction and score > alpha:
                    score = -self.negamax(pos, depth - 1, -beta, -alpha, ply + 1)
            pos.unmake()
            searched += 1
            if score > best:
                best = score
                best_move = m
                if score > alpha:
                    alpha = score
                    if score >= beta:
                        if quiet:
                            self.remember_cutoff(turn, m, depth, ply)
                        break
        self.path.pop()
        if best_move is None:
            # No legal move was searched. With futility a legal move may have been
            # skipped, but the first legal move is never skipped, so: no legal move.
            return self.terminal_score(in_check, ply)
        if best >= beta:
            bound = LOWER
        elif best > alpha_orig:
            bound = EXACT
        else:
            bound = UPPER
        FAST_TT[key] = (depth, bound, score_to_tt(best, ply), best_move)
        return best

    def root(self, pos, depth, moves):
        """Same as Searcher.root (moves are legal)."""
        self.path = []
        self.root_best = None
        self.root_depth = depth
        scored = []
        best = -INF
        for m in moves:
            pos.make(m, True)
            try:
                score = -self.negamax(pos, depth - 1, -INF, -best, 1)
            finally:
                pos.unmake()
            scored.append((score, m))
            if score > best:
                best = score
                self.root_best = m
        scored.sort(key=lambda x: -x[0])
        return best, [m for _, m in scored]


def to_chess_move(board, m):
    """Our int move as a python-chess Move. Castling is "king takes own rook" in
    Chess960 mode, and king to the g/c file on a standard (non-960) board."""
    f, t = m & 63, (m >> 6) & 63
    if m >> 15 == CASTLE and not board.chess960:
        t = (f & 56) + (6 if t > f else 2)
    return chess.Move(f, t, (m >> 12) & 7 or None)


def fast_get_move(board, time_limit, start):
    """slow_get_move()'s iterative deepening and time use, with the fast engine."""
    pos = Position.from_board(board)
    moves = pos.legal_moves()
    if len(FAST_TT) > FAST_TT_MAX:
        FAST_TT.clear()
    budget = max(0.02, min(time_limit * TIME_HARD, time_limit - TIME_MARGIN))
    s = FastSearcher()
    s.deadline = start + budget
    s.set_game(board)
    MOPUP_ON[0] = True
    if fast_evaluate(pos) > CONTEMPT_LEAD:
        s.contempt = -CONTEMPT
    ordered = s.order(pos, moves, 0)
    best_move = ordered[0]
    depth = 1
    prev_iter_time = 0.0
    prev_best = None
    while depth < 64:
        iter_start = time.perf_counter()
        try:
            score, ordered = s.root(pos, depth, ordered)
        except OutOfTime:
            if s.root_best is not None:
                best_move = s.root_best
            break
        changed = prev_best is not None and ordered[0] != prev_best
        prev_best = best_move = ordered[0]
        LAST_INFO.update(depth=depth, nodes=s.nodes)
        if abs(score) > MATE_BOUND:
            break
        now = time.perf_counter()
        iter_time = now - iter_start
        growth = 4.0
        if prev_iter_time > 0.001:
            growth = min(8.0, max(2.0, iter_time / prev_iter_time))
        fraction = TIME_START_UNSTABLE if changed else TIME_START_FRACTION
        if (now - start) + iter_time * growth * fraction > budget:
            break
        prev_iter_time = iter_time
        depth += 1
    return to_chess_move(board, best_move)


FAST_ON = True      # tools can switch the fast engine off to compare


def get_move(board: chess.Board, time_limit: float) -> chess.Move:
    """Standard Chess960 on a plain chess.Board: the fast engine. Anything else (another
    board class, i.e. a variant or the finals' rule change): the v5 engine. SAFETY NET:
    the fast engine's move must be in python-chess's legal moves; if it is not, or the
    fast engine raises any error, the v5 engine searches with the time that is left."""
    start = time.perf_counter()
    LAST_INFO.clear()
    if FAST_ON and type(board) is chess.Board and board.uci_variant == "chess":
        try:
            legal = list(board.legal_moves)
            if len(legal) == 1:
                return legal[0]
            # The search makes no reference cycles, so Python's cycle collector is
            # paused while it runs (about 15% faster); get_move turns it back on.
            gc.disable()
            try:
                move = fast_get_move(board, time_limit, start)
            finally:
                gc.freeze()          # everything alive now is long-lived: never scan it
                gc.enable()
            if move in legal:
                LAST_INFO["engine"] = "fast"
                return move
            LAST_INFO["fallback"] = "illegal " + move.uci()
        except Exception as e:                       # never crash: use the v5 engine
            LAST_INFO["fallback"] = repr(e)[:200]
        return slow_get_move(board, max(0.03, time_limit - (time.perf_counter() - start)))
    return slow_get_move(board, time_limit)
