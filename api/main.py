"""Chess API — a FastAPI service backed by python-chess.

Runs on port 8003. Game state is held in memory (a plain dict of
``game_id -> chess.Board``); restart the process and games are gone.
"""

from __future__ import annotations

import os
import subprocess
import threading
import uuid
from collections import Counter

import chess
from fastapi import FastAPI, HTTPException
from fastapi.responses import PlainTextResponse

from api import engine
from api.schemas import (
    CreateGameRequest,
    GameDetailResponse,
    GameResponse,
    HealthResponse,
    LegalMovesRequest,
    LegalMovesResponse,
    MoveRequest,
    MoveResponse,
)

app = FastAPI(
    title="Chess API",
    version="1.0.0",
    description="Create games, play UCI moves, query legal moves — backed by python-chess.",
)

# ---------------------------------------------------------------------------
# In-memory state
# ---------------------------------------------------------------------------

# game_id -> board. A lock guards mutation since uvicorn may use a thread pool
# for sync endpoints.
_GAMES: dict[str, chess.Board] = {}
_GAMES_LOCK = threading.Lock()

# Minimal request metrics for /metrics.
_REQUEST_COUNTS: Counter[tuple[str, str]] = Counter()
_METRICS_LOCK = threading.Lock()


def _git_commit() -> str:
    """Current git short SHA, or ``"dev"`` if unavailable."""
    try:
        repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        out = subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=repo_root,
            stderr=subprocess.DEVNULL,
        )
        return out.decode().strip() or "dev"
    except Exception:
        return "dev"


COMMIT = _git_commit()


# ---------------------------------------------------------------------------
# Metrics middleware
# ---------------------------------------------------------------------------


@app.middleware("http")
async def _count_requests(request, call_next):
    response = await call_next(request)
    # Use the matched route template when available so the label cardinality
    # stays bounded (e.g. "/games/{game_id}" rather than every uuid).
    route = request.scope.get("route")
    path = getattr(route, "path", request.url.path)
    with _METRICS_LOCK:
        _REQUEST_COUNTS[(request.method, path)] += 1
    return response


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _get_board(game_id: str) -> chess.Board:
    board = _GAMES.get(game_id)
    if board is None:
        raise HTTPException(status_code=404, detail=f"no such game: {game_id!r}")
    return board


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


@app.post("/games", response_model=GameResponse)
def create_game(body: CreateGameRequest | None = None) -> GameResponse:
    """Create a game from the standard start position, or from ``starting_fen``.

    An invalid ``starting_fen`` (malformed or describing an illegal position)
    → ``422``. The body itself is optional (``POST /games`` with no body works).
    """
    if body is None:
        body = CreateGameRequest()
    if body.starting_fen is None:
        board = chess.Board()
    else:
        try:
            board = engine.board_from_fen(body.starting_fen)
        except engine.InvalidFEN as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    game_id = uuid.uuid4().hex
    with _GAMES_LOCK:
        _GAMES[game_id] = board
    return GameResponse(
        game_id=game_id,
        fen=board.fen(),
        turn=engine.turn_of(board),
        status=engine.status_of(board),
    )


@app.post("/games/{game_id}/moves", response_model=MoveResponse)
def play_move(game_id: str, body: MoveRequest) -> MoveResponse:
    """Apply a UCI move to a game.

    - unknown ``game_id`` → ``404``
    - ``move`` not parseable as UCI → ``422``
    - move parses but is illegal in the current position → ``200`` with
      ``legal: false`` and the board left untouched
    - legal move → applied; ``status`` reflects any terminal outcome
    """
    try:
        move = engine.parse_uci_move(body.move)
    except engine.InvalidUCI as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    with _GAMES_LOCK:
        board = _get_board(game_id)
        legal = move in board.legal_moves
        if legal:
            board.push(move)
        return MoveResponse(
            game_id=game_id,
            fen=board.fen(),
            turn=engine.turn_of(board),
            status=engine.status_of(board),
            legal=legal,
            move_history=engine.move_history(board),
        )


@app.get("/games/{game_id}", response_model=GameDetailResponse)
def get_game(game_id: str) -> GameDetailResponse:
    """Fetch a game's current state, including the sorted list of legal moves."""
    with _GAMES_LOCK:
        board = _get_board(game_id)
        return GameDetailResponse(
            game_id=game_id,
            fen=board.fen(),
            turn=engine.turn_of(board),
            status=engine.status_of(board),
            move_history=engine.move_history(board),
            legal_moves=engine.legal_moves_uci(board),
        )


@app.post("/legal-moves", response_model=LegalMovesResponse)
def legal_moves(body: LegalMovesRequest) -> LegalMovesResponse:
    """List the legal moves in a position. Stateless — no game is created.

    A bad FEN → ``422``.
    """
    try:
        board = engine.board_from_fen(body.fen)
    except engine.InvalidFEN as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return LegalMovesResponse(
        fen=board.fen(),
        legal_moves=engine.legal_moves_uci(board),
        turn=engine.turn_of(board),
        is_game_over=engine.is_game_over(board),
    )


@app.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    """Liveness + build identifier."""
    return HealthResponse(status="ok", commit=COMMIT)


@app.get("/metrics", response_class=PlainTextResponse)
def metrics() -> PlainTextResponse:
    """Minimal Prometheus-text metrics: HTTP request counts + live game count."""
    with _METRICS_LOCK:
        counts = list(_REQUEST_COUNTS.items())
    with _GAMES_LOCK:
        n_games = len(_GAMES)

    lines = [
        "# HELP chess_http_requests_total Total HTTP requests handled.",
        "# TYPE chess_http_requests_total counter",
    ]
    for (method, path), count in sorted(counts):
        safe_path = path.replace("\\", "\\\\").replace('"', '\\"')
        lines.append(
            f'chess_http_requests_total{{method="{method}",path="{safe_path}"}} {count}'
        )
    lines.append("# HELP chess_games Number of games currently held in memory.")
    lines.append("# TYPE chess_games gauge")
    lines.append(f"chess_games {n_games}")
    return PlainTextResponse("\n".join(lines) + "\n", media_type="text/plain; version=0.0.4")
