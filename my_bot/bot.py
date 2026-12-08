"""
Chessbot League 2026 - our bot (v5).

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

Rules are never hard-coded: legal moves, checks and game endings all come from
python-chess, so the bot keeps working if the finals change the rules.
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


def mop_up(board, king_w, king_b):
    """Mop-up bonus from White's point of view (0 unless one side is clearly winning)."""
    if not king_w or not king_b or king_w & (king_w - 1) or king_b & (king_b - 1):
        return 0                                     # not exactly one king each (variants)
    occ_w, occ_b = board.occupied_co[chess.WHITE], board.occupied_co[chess.BLACK]
    lead = 0
    for p, bb in ((PAWN, board.pawns), (KNIGHT, board.knights), (BISHOP, board.bishops),
                  (ROOK, board.rooks), (QUEEN, board.queens)):
        lead += MOPUP_UNITS[p] * ((bb & occ_w).bit_count() - (bb & occ_b).bit_count())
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
        score += mop_up(board, kings & occ_w, kings & occ_b)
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
TT_MAX_ENTRIES = 400_000      # ~120 MB (measured); the table is emptied when it gets this big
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
# before it (at 0.25 s: 0.200 s; v4 stopped at 75%, 0.1875 s).
TIME_HARD = 0.80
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


def get_move(board: chess.Board, time_limit: float) -> chess.Move:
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
        # 80% of the limit, and always at least 50 ms before it (at 0.25 s: 0.200 s).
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

