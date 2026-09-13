"""Request and response contracts for the chess API."""

from typing import Literal

from pydantic import BaseModel, RootModel

Turn = Literal["white", "black"]
GameStatus = Literal["in_progress", "white_won", "black_won", "draw"]


class CreateGameRequest(BaseModel):
    starting_fen: str | None = None


class MoveRequest(BaseModel):
    move: str


class LegalMovesRequest(BaseModel):
    fen: str


class GameResponse(BaseModel):
    game_id: str
    fen: str
    turn: Turn
    status: GameStatus


class MoveResponse(GameResponse):
    legal: bool
    move_history: list[str]


class GameDetailResponse(GameResponse):
    move_history: list[str]
    legal_moves: list[str]


class LegalMovesResponse(BaseModel):
    fen: str
    legal_moves: list[str]
    turn: Turn
    is_game_over: bool


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"
    commit: str


class MetricsResponse(RootModel[str]):
    """Prometheus exposition text."""
