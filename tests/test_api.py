import subprocess

import chess
import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from pydantic import BaseModel

from api.main import create_app, git_commit


@pytest.fixture
def client():
    with TestClient(create_app()) as test_client:
        yield test_client


def create(client, fen=None):
    response = client.post("/games", json={} if fen is None else {"starting_fen": fen})
    assert response.status_code == 200, response.text
    return response.json()


def play(client, game_id, move):
    response = client.post(f"/games/{game_id}/moves", json={"move": move})
    assert response.status_code == 200, response.text
    return response.json()


def test_create_and_get_standard_game(client):
    game = create(client)
    assert game == {
        "game_id": game["game_id"], "fen": chess.STARTING_FEN,
        "turn": "white", "status": "in_progress",
    }
    assert game["game_id"]
    response = client.get(f"/games/{game['game_id']}")
    assert response.status_code == 200
    state = response.json()
    assert state == {
        **game, "move_history": [],
        "legal_moves": sorted(move.uci() for move in chess.Board().legal_moves),
    }
    assert len(state["legal_moves"]) == 20


def test_custom_fen_and_black_turn(client):
    board = chess.Board()
    board.push_uci("e2e4")
    game = create(client, board.fen())
    assert game["fen"] == board.fen()
    assert game["turn"] == "black"
    assert client.get(f"/games/{game['game_id']}").json()["move_history"] == []
    result = play(client, game["game_id"], "e7e5")
    board.push_uci("e7e5")
    assert result["fen"] == board.fen()
    assert result["turn"] == "white"
    assert result["move_history"] == ["e7e5"]


def test_legal_and_illegal_moves_preserve_history(client):
    game = create(client)
    board = chess.Board()
    for move in ["e2e4", "e7e5", "g1f3"]:
        board.push_uci(move)
        result = play(client, game["game_id"], move)
        assert result["legal"] is True
        assert result["fen"] == board.fen()
        assert result["move_history"] == [m.uci() for m in board.move_stack]
    before = client.get(f"/games/{game['game_id']}").json()
    result = play(client, game["game_id"], "f3g5")  # Wrong side to move.
    assert result["legal"] is False
    assert result["fen"] == before["fen"]
    assert result["move_history"] == before["move_history"]
    assert client.get(f"/games/{game['game_id']}").json() == before


@pytest.mark.parametrize("move", ["e2e5", "e3e4", "e7e5", "e1g1", "0000", "e2e4q"])
def test_parseable_illegal_moves(client, move):
    game = create(client)
    result = play(client, game["game_id"], move)
    assert result == {**game, "legal": False, "move_history": []}


@pytest.mark.parametrize("move", ["hello", "", "e2e9", "i2e4", "e2", "e7e8x", "e2e2", "e2-e4"])
def test_malformed_uci_is_422_and_does_not_mutate(client, move):
    game = create(client)
    before = client.get(f"/games/{game['game_id']}").json()
    response = client.post(f"/games/{game['game_id']}/moves", json={"move": move})
    assert response.status_code == 422
    assert client.get(f"/games/{game['game_id']}").json() == before


@pytest.mark.parametrize("move,king,rook", [("e1g1", "g1", "f1"), ("e1c1", "c1", "d1")])
def test_castling(client, move, king, rook):
    game = create(client, "r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1")
    result = play(client, game["game_id"], move)
    assert result["legal"] is True
    board = chess.Board(result["fen"])
    assert board.piece_at(chess.parse_square(king)) == chess.Piece(chess.KING, chess.WHITE)
    assert board.piece_at(chess.parse_square(rook)) == chess.Piece(chess.ROOK, chess.WHITE)
    assert not board.has_castling_rights(chess.WHITE)


@pytest.mark.parametrize("fen", [
    "k4r2/8/8/8/8/8/8/4K2R w K - 0 1",  # Through check on f1.
    "k3r3/8/8/8/8/8/8/4K2R w K - 0 1",  # Out of check.
    "k5r1/8/8/8/8/8/8/4K2R w K - 0 1",  # Into check on g1.
    "k7/8/8/8/8/8/8/4K2R w - - 0 1",     # No castling rights.
])
def test_illegal_castling(client, fen):
    game = create(client, fen)
    result = play(client, game["game_id"], "e1g1")
    assert result == {**game, "legal": False, "move_history": []}


def test_en_passant(client):
    game = create(client)
    moves = ["e2e4", "a7a6", "e4e5", "d7d5", "e5d6"]
    for move in moves:
        result = play(client, game["game_id"], move)
        assert result["legal"] is True
    board = chess.Board(result["fen"])
    assert board.piece_at(chess.D6) == chess.Piece(chess.PAWN, chess.WHITE)
    assert board.piece_at(chess.D5) is None
    assert board.piece_at(chess.E5) is None
    assert result["move_history"] == moves


def test_en_passant_expires(client):
    game = create(client, "7k/8/8/3pP3/8/8/8/K7 w - d6 0 2")
    assert play(client, game["game_id"], "a1b1")["legal"]
    assert play(client, game["game_id"], "h8g8")["legal"]
    before = client.get(f"/games/{game['game_id']}").json()
    result = play(client, game["game_id"], "e5d6")
    assert result["legal"] is False
    assert result["fen"] == before["fen"]


@pytest.mark.parametrize("promotion", ["q", "r", "b", "n"])
def test_promotion_and_underpromotion(client, promotion):
    game = create(client, "7k/4P3/8/8/8/8/8/K7 w - - 0 1")
    move = "e7e8" + promotion
    assert move in client.get(f"/games/{game['game_id']}").json()["legal_moves"]
    result = play(client, game["game_id"], move)
    assert result["legal"] is True
    assert chess.Board(result["fen"]).piece_at(chess.E8).symbol() == promotion.upper()
    assert result["move_history"] == [move]


def test_promotion_requires_piece(client):
    game = create(client, "7k/4P3/8/8/8/8/8/K7 w - - 0 1")
    assert play(client, game["game_id"], "e7e8") == {**game, "legal": False, "move_history": []}


@pytest.mark.parametrize("fen,move", [
    ("k3r3/8/8/8/8/8/4R3/4K3 w - - 0 1", "e2d2"),
    ("k3r3/8/8/8/8/8/1R6/4K3 w - - 0 1", "b2b3"),
    ("k7/8/8/r4pPK/8/8/8/8 w - f6 0 2", "g5f6"),  # En passant exposes king.
])
def test_pins_and_leaving_king_in_check(client, fen, move):
    game = create(client, fen)
    assert move not in client.get(f"/games/{game['game_id']}").json()["legal_moves"]
    assert play(client, game["game_id"], move) == {**game, "legal": False, "move_history": []}


@pytest.mark.parametrize("moves,winner", [
    (["f2f3", "e7e5", "g2g4", "d8h4"], "black_won"),
    (["e2e4", "e7e5", "d1h5", "b8c6", "f1c4", "g8f6", "h5f7"], "white_won"),
])
def test_checkmate(client, moves, winner):
    game = create(client)
    for move in moves:
        result = play(client, game["game_id"], move)
        assert result["legal"] is True
    assert result["status"] == winner
    detail = client.get(f"/games/{game['game_id']}").json()
    assert detail["status"] == winner
    assert detail["legal_moves"] == []
    assert create(client, result["fen"])["status"] == winner
    assert client.post("/legal-moves", json={"fen": result["fen"]}).json()["is_game_over"]
    rejected = play(client, game["game_id"], "a2a3")
    assert rejected == {**result, "legal": False}


@pytest.mark.parametrize("fen", [
    "7k/5Q2/6K1/8/8/8/8/8 b - - 0 1",  # Stalemate.
    "k7/8/8/8/8/8/8/7K w - - 0 1",     # Insufficient material.
    "k7/8/8/8/8/8/8/1R5K w - - 100 1", # Fifty-move rule.
    "k7/8/8/8/8/8/8/1R5K w - - 150 1", # Seventy-five-move rule.
])
def test_draw_positions(client, fen):
    game = create(client, fen)
    assert game["status"] == "draw"
    assert client.get(f"/games/{game['game_id']}").json()["status"] == "draw"
    response = client.post("/legal-moves", json={"fen": fen})
    assert response.status_code == 200
    assert response.json()["is_game_over"] is True
    assert response.json()["legal_moves"] == sorted(m.uci() for m in chess.Board(fen).legal_moves)


@pytest.mark.parametrize("fen,move", [
    ("7k/4Q3/6K1/8/8/8/8/8 w - - 0 1", "e7f7"),  # Stalemate.
    ("k7/8/8/8/8/8/6b1/7K w - - 0 1", "h1g2"), # Capture to bare kings.
    ("k7/8/8/8/8/8/8/1R5K w - - 99 1", "b1b2"), # Completed fifty-move draw.
])
def test_move_updates_draw_status(client, fen, move):
    game = create(client, fen)
    result = play(client, game["game_id"], move)
    assert result["legal"] is True
    assert result["status"] == "draw"


@pytest.mark.parametrize("halfmoves,expected", [
    (98, "in_progress"), (99, "in_progress"), (100, "draw"), (150, "draw"),
])
def test_fifty_move_boundary_across_endpoints(client, halfmoves, expected):
    fen = f"4k3/8/8/8/8/8/8/R3K3 w - - {halfmoves} 60"
    game = create(client, fen)
    assert game["status"] == expected
    assert client.get(f"/games/{game['game_id']}").json()["status"] == expected
    response = client.post("/legal-moves", json={"fen": fen})
    assert response.status_code == 200
    assert response.json()["is_game_over"] is (expected == "draw")


def test_fifty_move_draw_requires_completed_move(client):
    game = create(client, "4k3/8/8/8/8/8/8/R3K3 w - - 98 60")
    first = play(client, game["game_id"], "a1a2")
    assert first["legal"] is True
    assert first["status"] == "in_progress"
    assert chess.Board(first["fen"]).halfmove_clock == 99
    illegal = play(client, game["game_id"], "a2a3")
    assert illegal == {**first, "legal": False}
    final = play(client, game["game_id"], "e8e7")
    assert final["legal"] is True
    assert final["status"] == "draw"
    assert chess.Board(final["fen"]).halfmove_clock == 100
    assert final["move_history"] == ["a1a2", "e8e7"]
    assert client.get(f"/games/{game['game_id']}").json()["status"] == "draw"


@pytest.mark.parametrize("fen,move", [
    ("4k3/8/8/8/8/8/P7/R3K3 w - - 99 60", "a2a3"),
    ("4k3/8/8/8/8/8/n7/R3K3 w - - 99 60", "a1a2"),
])
def test_zeroing_move_prevents_fifty_move_draw(client, fen, move):
    game = create(client, fen)
    assert game["status"] == "in_progress"
    result = play(client, game["game_id"], move)
    assert result["legal"] is True
    assert result["status"] == "in_progress"
    assert chess.Board(result["fen"]).halfmove_clock == 0


def test_threefold_still_draws_at_halfmove_99(client):
    game = create(client, chess.STARTING_FEN.replace("0 1", "92 1"))
    for move in ["g1f3", "g8f6", "f3g1", "f6g8", "g1f3", "g8f6", "f3g1"]:
        result = play(client, game["game_id"], move)
        assert result["legal"] is True
    assert chess.Board(result["fen"]).halfmove_clock == 99
    assert result["status"] == "draw"


def test_threefold_claim_and_fivefold_repetition(client):
    game = create(client)
    cycle = ["g1f3", "g8f6", "f3g1", "f6g8"]
    for index, move in enumerate(cycle * 4):
        result = play(client, game["game_id"], move)
        assert result["legal"] is True
        assert result["status"] == ("in_progress" if index < 6 else "draw")
    assert len(result["move_history"]) == 16
    assert client.get(f"/games/{game['game_id']}").json()["status"] == "draw"
    # FEN cannot convey repetition history; the stateless endpoint has none.
    assert client.post("/legal-moves", json={"fen": result["fen"]}).json()["is_game_over"] is False


def test_legal_moves_is_stateless_sorted_and_canonical(client):
    response = client.post("/legal-moves", json={"fen": chess.STARTING_FEN})
    assert response.status_code == 200
    assert response.json() == {
        "fen": chess.STARTING_FEN,
        "legal_moves": sorted(m.uci() for m in chess.Board().legal_moves),
        "turn": "white", "is_game_over": False,
    }
    assert "chess_api_games 0\n" in client.get("/metrics").text


@pytest.mark.parametrize("fen", [
    "garbage", "", "8/8/8/8/8/8/8/8 w - - 0 1",  # Missing kings.
    "9/8/8/8/8/8/8/K6k w - - 0 1",              # Malformed rank.
    "k7/8/8/8/8/8/8/7K x - - 0 1",              # Invalid side.
    "k7/8/8/8/8/8/8/7K w - - -1 1",             # Invalid clock.
    "k7/8/8/8/8/8/8/6KK w - - 0 1",             # Too many kings.
    "k7/8/8/8/8/8/8/P6K w - - 0 1",             # Pawn on back rank.
    "k7/8/8/8/8/8/8/R6K w - - 0 1",             # Opponent already in check.
    "k7/8/8/8/8/8/8/7K w K - 0 1",              # Impossible castling rights.
    "k7/8/8/8/8/8/8/7K w - e3 0 1",             # Impossible en passant.
    "8/8/8/8/8/8/6k1/7K w - - 0 1",             # Adjacent kings.
])
@pytest.mark.parametrize("path,key", [("/games", "starting_fen"), ("/legal-moves", "fen")])
def test_invalid_fens_are_422(client, fen, path, key):
    assert client.post(path, json={key: fen}).status_code == 422


@pytest.mark.parametrize("path,body", [
    ("/games", {"starting_fen": 123}), ("/games", []),
    ("/legal-moves", {}), ("/legal-moves", {"fen": None}),
    ("/legal-moves", {"fen": 123}),
])
def test_invalid_request_bodies(client, path, body):
    assert client.post(path, json=body).status_code == 422


@pytest.mark.parametrize("body", [{}, {"move": None}, {"move": 123}, []])
def test_invalid_move_bodies(client, body):
    game = create(client)
    assert client.post(f"/games/{game['game_id']}/moves", json=body).status_code == 422


def test_missing_bodies(client):
    game = create(client)
    for path in ["/games", "/legal-moves", f"/games/{game['game_id']}/moves"]:
        assert client.post(path).status_code == 422


def test_unknown_games_are_404(client):
    assert client.get("/games/missing").status_code == 404
    assert client.post("/games/missing/moves", json={"move": "e2e4"}).status_code == 404


def test_games_are_isolated(client):
    first, second = create(client), create(client)
    assert first["game_id"] != second["game_id"]
    play(client, first["game_id"], "e2e4")
    other = client.get(f"/games/{second['game_id']}").json()
    assert other["fen"] == chess.STARTING_FEN
    assert other["move_history"] == []


def test_health_and_metrics(client):
    health = client.get("/health")
    assert health.status_code == 200
    assert health.json() == {"status": "ok", "commit": git_commit()}
    assert health.json()["commit"]
    create(client)
    metrics = client.get("/metrics")
    assert metrics.status_code == 200
    assert metrics.headers["content-type"].startswith("text/plain")
    assert "# TYPE chess_api_requests_total counter\n" in metrics.text
    assert "chess_api_requests_total 3\n" in metrics.text
    assert "chess_api_games 1\n" in metrics.text


def test_git_commit_available_and_fallback(monkeypatch):
    def success(*args, **kwargs):
        return subprocess.CompletedProcess(args[0], 0, stdout="abc1234\n")

    monkeypatch.setattr(subprocess, "run", success)
    assert git_commit() == "abc1234"

    def missing(*args, **kwargs):
        raise FileNotFoundError("git unavailable")

    monkeypatch.setattr(subprocess, "run", missing)
    assert git_commit() == "dev"


def test_all_api_routes_have_pydantic_response_models(client):
    for route in client.app.routes:
        if isinstance(route, APIRoute):
            assert issubclass(route.response_model, BaseModel)
    assert client.get("/openapi.json").status_code == 200
