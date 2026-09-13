"""In-memory FastAPI service using python-chess as the rules engine."""

from pathlib import Path
import subprocess
from threading import RLock
from uuid import uuid4

import chess
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import PlainTextResponse

from api.schemas import (
    CreateGameRequest,
    GameDetailResponse,
    GameResponse,
    GameStatus,
    HealthResponse,
    LegalMovesRequest,
    LegalMovesResponse,
    MetricsResponse,
    MoveRequest,
    MoveResponse,
    Turn,
)


def parse_board(fen: str) -> chess.Board:
    try:
        board = chess.Board(fen)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="Invalid FEN") from exc
    if not board.is_valid():
        raise HTTPException(status_code=422, detail="Invalid chess position")
    return board


def turn(board: chess.Board) -> Turn:
    return "white" if board.turn == chess.WHITE else "black"


def status(board: chess.Board) -> GameStatus:
    outcome = board.outcome(claim_draw=True)
    if outcome is None:
        return "in_progress"
    # A prospective fifty-move claim at halfmove 99 does not end the API game:
    # the non-zeroing move must actually be played. Repetition can still draw.
    if (
        outcome.termination == chess.Termination.FIFTY_MOVES
        and not board.is_fifty_moves()
        and not board.can_claim_threefold_repetition()
    ):
        return "in_progress"
    if outcome.winner is None:
        return "draw"
    return "white_won" if outcome.winner == chess.WHITE else "black_won"


def snapshot(game_id: str, board: chess.Board) -> GameResponse:
    return GameResponse(game_id=game_id, fen=board.fen(), turn=turn(board), status=status(board))


def history(board: chess.Board) -> list[str]:
    return [move.uci() for move in board.move_stack]


def legal_moves(board: chess.Board) -> list[str]:
    return sorted(move.uci() for move in board.legal_moves)


def git_commit() -> str:
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=Path(__file__).resolve().parent.parent,
            capture_output=True,
            text=True,
            check=True,
            timeout=2,
        )
        return result.stdout.strip() or "dev"
    except (OSError, subprocess.SubprocessError):
        return "dev"


def create_app() -> FastAPI:
    app = FastAPI(title="Chess API")
    games: dict[str, chess.Board] = {}
    lock = RLock()
    commit = git_commit()
    app.state.request_count = 0

    @app.middleware("http")
    async def count_requests(request: Request, call_next):
        app.state.request_count += 1
        return await call_next(request)

    def get_board(game_id: str) -> chess.Board:
        if game_id not in games:
            raise HTTPException(status_code=404, detail="Game not found")
        return games[game_id]

    @app.post("/games", response_model=GameResponse)
    def create_game(body: CreateGameRequest) -> GameResponse:
        board = chess.Board() if body.starting_fen is None else parse_board(body.starting_fen)
        game_id = str(uuid4())
        with lock:
            games[game_id] = board
            return snapshot(game_id, board)

    @app.post("/games/{game_id}/moves", response_model=MoveResponse)
    def make_move(game_id: str, body: MoveRequest) -> MoveResponse:
        with lock:
            board = get_board(game_id)
            try:
                move = chess.Move.from_uci(body.move)
            except ValueError as exc:
                raise HTTPException(status_code=422, detail="Invalid UCI move") from exc
            legal = move in board.legal_moves
            if legal:
                board.push(move)
            return MoveResponse(
                **snapshot(game_id, board).model_dump(), legal=legal, move_history=history(board)
            )

    @app.get("/games/{game_id}", response_model=GameDetailResponse)
    def get_game(game_id: str) -> GameDetailResponse:
        with lock:
            board = get_board(game_id)
            return GameDetailResponse(
                **snapshot(game_id, board).model_dump(),
                move_history=history(board),
                legal_moves=legal_moves(board),
            )

    @app.post("/legal-moves", response_model=LegalMovesResponse)
    def get_legal_moves(body: LegalMovesRequest) -> LegalMovesResponse:
        board = parse_board(body.fen)
        return LegalMovesResponse(
            fen=board.fen(), legal_moves=legal_moves(board), turn=turn(board),
            is_game_over=status(board) != "in_progress",
        )

    @app.get("/health", response_model=HealthResponse)
    def health() -> HealthResponse:
        return HealthResponse(commit=commit)

    @app.get("/metrics", response_model=MetricsResponse, response_class=PlainTextResponse)
    def metrics() -> MetricsResponse:
        with lock:
            active_games = len(games)
        return MetricsResponse(
            "# HELP chess_api_requests_total Total HTTP requests received.\n"
            "# TYPE chess_api_requests_total counter\n"
            f"chess_api_requests_total {app.state.request_count}\n"
            "# HELP chess_api_games Number of games stored in memory.\n"
            "# TYPE chess_api_games gauge\n"
            f"chess_api_games {active_games}\n"
        )

    return app


app = create_app()
