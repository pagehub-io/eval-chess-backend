"""Thin wrappers around :mod:`chess` (python-chess).

All chess semantics (legality, turn, terminal outcome, FEN validation) live
here so the FastAPI layer in :mod:`api.main` stays a dumb translation of
HTTP <-> these helpers.
"""

from __future__ import annotations

import chess

# Status strings as used by the API (kept in sync with ``api.schemas.GameStatus``).
IN_PROGRESS = "in_progress"
WHITE_WON = "white_won"
BLACK_WON = "black_won"
DRAW = "draw"


def turn_of(board: chess.Board) -> str:
    """``"white"`` if it is White to move, else ``"black"`` — derived from the board."""
    return "white" if board.turn == chess.WHITE else "black"


def status_of(board: chess.Board) -> str:
    """Terminal-aware status string.

    A game is ``"white_won"`` / ``"black_won"`` on checkmate and ``"draw"`` on
    any drawn terminal position; otherwise ``"in_progress"``. "Drawn terminal
    position" is *claim-aware* in the sense that claimable draws count once the
    condition has actually been reached on the board:

    - stalemate
    - insufficient material
    - the 50-move rule — ``board.halfmove_clock >= 100`` (this also subsumes the
      forced seventy-five-move rule)
    - threefold repetition — the current position has occurred at least three
      times (this also subsumes the forced fivefold-repetition rule)

    Note we deliberately do *not* use python-chess's one-ply look-ahead in
    ``can_claim_*`` / ``is_game_over(claim_draw=True)``: a position at
    ``halfmove_clock == 99`` (or one repetition shy of three) is still
    ``"in_progress"`` — it only becomes a draw once the move that reaches the
    threshold is actually played.
    """
    if board.is_checkmate():
        # The side to move has been mated.
        return WHITE_WON if board.turn == chess.BLACK else BLACK_WON
    if (
        board.is_stalemate()
        or board.is_insufficient_material()
        or board.is_fifty_moves()  # halfmove_clock >= 100 (covers the 75-move rule)
        or board.is_repetition(3)  # occurred >= 3 times (covers fivefold repetition)
    ):
        return DRAW
    return IN_PROGRESS


def is_game_over(board: chess.Board) -> bool:
    """``True`` iff the game has a terminal outcome — consistent with
    :func:`status_of` (same no-look-ahead semantics)."""
    return status_of(board) != IN_PROGRESS


def legal_moves_uci(board: chess.Board) -> list[str]:
    """Legal moves in the position as UCI strings, plain-ascending sorted."""
    return sorted(move.uci() for move in board.legal_moves)


def move_history(board: chess.Board) -> list[str]:
    """The moves played on this board (since it was created), as UCI strings."""
    return [move.uci() for move in board.move_stack]


class InvalidFEN(ValueError):
    """Raised by :func:`board_from_fen` when a FEN is syntactically or
    semantically invalid."""


def board_from_fen(fen: str) -> chess.Board:
    """Build a :class:`chess.Board` from ``fen``.

    Raises :class:`InvalidFEN` for a FEN that is malformed *or* describes an
    illegal position (no kings, side-not-to-move in check, pawns on the back
    rank, bad en-passant square, too many checkers, ...).
    """
    if not isinstance(fen, str) or not fen.strip():
        raise InvalidFEN("FEN must be a non-empty string")
    try:
        board = chess.Board(fen)
    except (ValueError, IndexError, TypeError) as exc:  # python-chess raises ValueError
        raise InvalidFEN(f"malformed FEN: {exc}") from exc
    if not board.is_valid():
        raise InvalidFEN(f"illegal position: {board.status()!r}")
    return board


class InvalidUCI(ValueError):
    """Raised by :func:`parse_uci_move` when a move string is not parseable as UCI."""


def parse_uci_move(uci: str) -> chess.Move:
    """Parse ``uci`` into a :class:`chess.Move` (no legality check).

    Raises :class:`InvalidUCI` for garbage like ``"hello"`` or malformed
    coordinates like ``"e2e9"``. A successfully parsed move may still be illegal
    in a given position — that is the caller's job to check against
    ``board.legal_moves``.
    """
    if not isinstance(uci, str):
        raise InvalidUCI("move must be a string")
    try:
        move = chess.Move.from_uci(uci.strip())
    except (chess.InvalidMoveError, ValueError) as exc:
        raise InvalidUCI(f"not a UCI move: {uci!r}") from exc
    # Note: "0000" parses to the null move. We don't reject it here; it will
    # simply not be in ``board.legal_moves`` and so be reported ``legal: false``.
    return move
