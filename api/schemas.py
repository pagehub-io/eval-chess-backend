"""Pydantic request/response models for the chess API.

Every route in :mod:`api.main` uses one of these as its ``response_model`` (the
sole exceptions are ``/metrics``, which by definition must emit Prometheus text
rather than JSON). Every request body is one of the ``*Request`` models below.
"""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field

# A game is either still being played or has reached a terminal outcome.
GameStatus = Literal["in_progress", "white_won", "black_won", "draw"]
# Whose turn it is, derived from the board (never tracked separately).
Turn = Literal["white", "black"]


class CreateGameRequest(BaseModel):
    """Body for ``POST /games``. ``starting_fen`` is optional; when omitted the
    standard chess start position is used."""

    starting_fen: Optional[str] = Field(
        default=None,
        description="FEN to start the game from. Omit for the standard start position.",
    )


class GameResponse(BaseModel):
    """Returned by ``POST /games``."""

    game_id: str
    fen: str
    turn: Turn
    status: GameStatus


class MoveRequest(BaseModel):
    """Body for ``POST /games/{game_id}/moves``."""

    move: str = Field(description='UCI move, e.g. "e2e4" or "e7e8q".')


class MoveResponse(BaseModel):
    """Returned by ``POST /games/{game_id}/moves``.

    ``legal`` is ``False`` when the supplied move parses as UCI but is not legal
    in the current position; in that case ``fen``/``move_history`` are unchanged.
    """

    game_id: str
    fen: str
    turn: Turn
    status: GameStatus
    legal: bool
    move_history: list[str]


class GameDetailResponse(BaseModel):
    """Returned by ``GET /games/{game_id}``."""

    game_id: str
    fen: str
    turn: Turn
    status: GameStatus
    move_history: list[str]
    legal_moves: list[str]


class LegalMovesRequest(BaseModel):
    """Body for ``POST /legal-moves``."""

    fen: str = Field(description="FEN of the position to inspect.")


class LegalMovesResponse(BaseModel):
    """Returned by ``POST /legal-moves``. Stateless — no game is created."""

    fen: str
    legal_moves: list[str]
    turn: Turn
    is_game_over: bool


class HealthResponse(BaseModel):
    """Returned by ``GET /health``."""

    status: str
    commit: str
