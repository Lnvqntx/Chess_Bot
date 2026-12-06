"""
Chessbot League 2026 - our bot (v1).

How it thinks, in one paragraph:
  get_move() runs ITERATIVE DEEPENING: it searches 1 move deep, then 2, then 3 ...
  until the time budget is used up, always remembering the best move of the last
  finished search. Each search is NEGAMAX with ALPHA-BETA PRUNING (minimax that
  skips lines that cannot change the result). At the end of each line, a
  QUIESCENCE SEARCH keeps playing captures until the position is quiet, so the bot
  does not misjudge a position in the middle of an exchange. Positions are scored
  by EVALUATE(): material + piece-square tables, blended between middlegame and
  endgame values by how much material is left (a "tapered" evaluation).

Rules are never hard-coded: legal moves, checks and game endings all come from
python-chess, so the bot keeps working if the finals change the rules.
"""

import time

import chess

# ---------------------------------------------------------------------------
# Evaluation
# ---------------------------------------------------------------------------
PAWN, KNIGHT, BISHOP, ROOK, QUEEN, KING = 1, 2, 3, 4, 5, 6

# Piece values (centipawns), middlegame / endgame.
MG_VALUE = [0, 82, 337, 365, 477, 1025, 0]
EG_VALUE = [0, 94, 281, 297, 512, 936, 0]

# How much each piece counts towards "middlegame-ness" (24 = all pieces on board).
PHASE_WEIGHT = [0, 0, 1, 1, 2, 4, 0]
MAX_PHASE = 24

MATE = 100000
MATE_BOUND = MATE - 1000          # scores above this mean "forced mate found"
INF = 10 * MATE


def _centre(sq):
    """0 on the edge ... 3 in the four centre squares."""
    f, r = chess.square_file(sq), chess.square_rank(sq)
    return min(f, 7 - f, r, 7 - r)


def _build_tables():
    """
    Piece-square tables, computed from simple rules instead of typed-in numbers.
    Written from White's point of view (rank 0 = White's back rank).
    Returns MG[piece][sq], EG[piece][sq] bonuses.
    """
    mg = [[0] * 64 for _ in range(7)]
    eg = [[0] * 64 for _ in range(7)]
    for sq in range(64):
        f, r = chess.square_file(sq), chess.square_rank(sq)
        c = _centre(sq)
        centre_files = 3 - min(f, 7 - f)            # 0 on a/h file ... 3 on d/e file

        # Pawns: advance them, especially in the centre; in the endgame, pushing is everything.
        if 1 <= r <= 6:
            mg[PAWN][sq] = (r - 1) * 6 + (centre_files * 5 if 2 <= r <= 4 else 0)
            if r == 1 and centre_files == 3:
                mg[PAWN][sq] -= 10                    # don't leave d/e pawns at home
            eg[PAWN][sq] = (r - 1) * (r - 1) * 4
        # Knights love the centre, hate the rim.
        mg[KNIGHT][sq] = c * 12 - 20 + (6 if r >= 4 else 0)
        eg[KNIGHT][sq] = c * 8 - 15
        # Bishops: mild centralisation, avoid corners.
        mg[BISHOP][sq] = c * 6 - 8 + (4 if r == 1 or r == 4 else 0)
        eg[BISHOP][sq] = c * 5 - 8
        # Rooks: 7th rank, central files a little.
        mg[ROOK][sq] = (15 if r == 6 else 0) + (centre_files * 3 if r == 0 else 0)
        eg[ROOK][sq] = (10 if r == 6 else 0)
        # Queen: slight centralisation, don't rush forward early.
        mg[QUEEN][sq] = c * 3 - (8 if r >= 5 else 0)
        eg[QUEEN][sq] = c * 6 - 8
        # King: hide on the back rank, near a corner, in the middlegame;
        # walk to the centre in the endgame.
        mg[KING][sq] = (20 - (3 - min(f, 7 - f)) * 10 if r == 0 else -15 * r - 10)
        eg[KING][sq] = c * 12 - 20
    return mg, eg


def _colour_tables():
    """Final tables per colour, with piece values baked in: T[colour][piece][sq]."""
    mg, eg = _build_tables()
    MG = [[[0] * 64 for _ in range(7)] for _ in range(2)]
    EG = [[[0] * 64 for _ in range(7)] for _ in range(2)]
    for p in range(1, 7):
        for sq in range(64):
            MG[chess.WHITE][p][sq] = MG_VALUE[p] + mg[p][sq]
            EG[chess.WHITE][p][sq] = EG_VALUE[p] + eg[p][sq]
            MG[chess.BLACK][p][sq] = MG_VALUE[p] + mg[p][chess.square_mirror(sq)]
            EG[chess.BLACK][p][sq] = EG_VALUE[p] + eg[p][chess.square_mirror(sq)]
    return MG, EG


MG_TABLE, EG_TABLE = _colour_tables()
_scan = chess.scan_forward


def evaluate(board):
    """Score of the position from the side to move's point of view (centipawns)."""
    mg = eg = 0
    phase = 0
    occ_w = board.occupied_co[chess.WHITE]
    occ_b = board.occupied_co[chess.BLACK]
    for p, bb in ((PAWN, board.pawns), (KNIGHT, board.knights), (BISHOP, board.bishops),
                  (ROOK, board.rooks), (QUEEN, board.queens), (KING, board.kings)):
        if not bb:
            continue
        tw_mg, tw_eg = MG_TABLE[chess.WHITE][p], EG_TABLE[chess.WHITE][p]
        tb_mg, tb_eg = MG_TABLE[chess.BLACK][p], EG_TABLE[chess.BLACK][p]
        w = bb & occ_w
        b = bb & occ_b
        for sq in _scan(w):
            mg += tw_mg[sq]
            eg += tw_eg[sq]
        for sq in _scan(b):
            mg -= tb_mg[sq]
            eg -= tb_eg[sq]
        phase += PHASE_WEIGHT[p] * chess.popcount(bb)
    # Bishop pair.
    if chess.popcount(board.bishops & occ_w) >= 2:
        mg += 30
        eg += 50
    if chess.popcount(board.bishops & occ_b) >= 2:
        mg -= 30
        eg -= 50
    if phase > MAX_PHASE:
        phase = MAX_PHASE
    score = (mg * phase + eg * (MAX_PHASE - phase)) // MAX_PHASE
    return score if board.turn == chess.WHITE else -score


# ---------------------------------------------------------------------------
# Search
# ---------------------------------------------------------------------------
class OutOfTime(Exception):
    pass


# Most-valuable-victim / least-valuable-attacker ordering values.
ORDER_VALUE = [0, 1, 3, 3, 5, 9, 20]


class Searcher:
    def __init__(self):
        self.nodes = 0
        self.deadline = 0.0
        self.killers = [[None, None] for _ in range(128)]

    def check_time(self):
        self.nodes += 1
        if (self.nodes & 63) == 0 and time.perf_counter() > self.deadline:
            raise OutOfTime

    # -- game-over handling, delegated to python-chess so rule changes just work --
    def terminal_score(self, board, ply):
        outcome = board.outcome()
        if outcome is None or outcome.winner is None:
            return 0
        return (MATE - ply) if outcome.winner == board.turn else -(MATE - ply)

    def order(self, board, moves, ply, first=None):
        killers = self.killers[ply] if ply < 128 else (None, None)

        def key(m):
            if m == first:
                return -1000
            s = 0
            if m.promotion:
                s -= 800 + ORDER_VALUE[m.promotion] * 10
            if board.is_capture(m):
                victim = board.piece_type_at(m.to_square) or PAWN      # en passant -> pawn
                attacker = board.piece_type_at(m.from_square) or PAWN
                s -= 100 + ORDER_VALUE[victim] * 10 - ORDER_VALUE[attacker]
            elif m == killers[0] or m == killers[1]:
                s -= 50
            return s

        moves.sort(key=key)
        return moves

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
        for m in self.order(board, moves, ply):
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
        self.check_time()
        # Draws by repetition / 50-move rule (treat a single repetition as a draw inside the search).
        if ply > 0 and (board.halfmove_clock >= 100 or
                        (board.halfmove_clock >= 4 and board.is_repetition(2))):
            return 0
        if board.is_variant_end():
            return self.terminal_score(board, ply)
        moves = list(board.legal_moves)
        if not moves:
            return self.terminal_score(board, ply)
        if depth <= 0:
            return self.quiesce(board, alpha, beta, ply, 8)

        best = -INF
        for m in self.order(board, moves, ply):
            board.push(m)
            score = -self.negamax(board, depth - 1, -beta, -alpha, ply + 1)
            board.pop()
            if score > best:
                best = score
                if score > alpha:
                    alpha = score
                    if score >= beta:
                        if not board.is_capture(m) and ply < 128:
                            k = self.killers[ply]
                            if k[0] != m:
                                k[1] = k[0]
                                k[0] = m
                        break
        return best

    def root(self, board, depth, moves, alpha=-INF, beta=INF):
        """Search every root move; returns (best_score, moves sorted best-first)."""
        scored = []
        best = -INF
        for m in moves:
            board.push(m)
            try:
                score = -self.negamax(board, depth - 1, -beta, -max(alpha, best), 1)
            finally:
                board.pop()
            scored.append((score, m))
            if score > best:
                best = score
        scored.sort(key=lambda x: -x[0])
        return best, [m for _, m in scored]


def get_move(board: chess.Board, time_limit: float) -> chess.Move:
    start = time.perf_counter()
    moves = list(board.legal_moves)
    if len(moves) == 1:
        return moves[0]
    best_move = moves[0]
    try:
        # Hard stop well inside the limit (the arena PC may be slower than ours),
        # and don't start a new depth unless there is plenty of time left.
        budget = max(0.02, min(time_limit * 0.7, time_limit - 0.08))
        s = Searcher()
        s.deadline = start + budget
        ordered = s.order(board, moves, 0)
        best_move = ordered[0]
        depth = 1
        while depth < 64:
            try:
                score, ordered = s.root(board, depth, ordered)
            except OutOfTime:
                break
            best_move = ordered[0]
            if abs(score) > MATE_BOUND:          # forced mate found, no need to look deeper
                break
            if time.perf_counter() - start > budget * 0.5:
                break
            depth += 1
    except Exception:
        pass                                     # never crash: fall back to the best move so far
    return best_move
