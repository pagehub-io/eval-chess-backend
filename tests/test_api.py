"""Endpoint tests for the chess API.

Run with ``make test`` (i.e. ``python -m pytest``) from the repo root.
"""

from __future__ import annotations

import chess
import pytest
from fastapi.testclient import TestClient

from api.main import app

client = TestClient(app)

START_FEN = chess.STARTING_FEN


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #


def new_game(starting_fen: str | None = None) -> dict:
    body = {} if starting_fen is None else {"starting_fen": starting_fen}
    r = client.post("/games", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def play(game_id: str, move: str):
    return client.post(f"/games/{game_id}/moves", json={"move": move})


# --------------------------------------------------------------------------- #
# POST /games
# --------------------------------------------------------------------------- #


def test_create_default_game():
    g = new_game()
    assert set(g.keys()) == {"game_id", "fen", "turn", "status"}
    assert g["fen"] == START_FEN
    assert g["turn"] == "white"
    assert g["status"] == "in_progress"
    assert isinstance(g["game_id"], str) and g["game_id"]


def test_create_game_no_body_at_all():
    r = client.post("/games")
    assert r.status_code == 200, r.text
    assert r.json()["fen"] == START_FEN


def test_create_game_from_valid_fen():
    fen = "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq e3 0 1"
    g = new_game(fen)
    # python-chess normalises FENs (e.g. it drops an e.p. square when no capture
    # is actually possible); the game must reflect the position, not the bytes.
    assert chess.Board(g["fen"]) == chess.Board(fen)
    assert g["turn"] == "black"
    assert g["status"] == "in_progress"


def test_create_game_round_trips_plain_fen():
    fen = "r1bqkbnr/pppp1ppp/2n5/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq - 2 3"
    g = new_game(fen)
    assert g["fen"] == fen  # no e.p. square -> exact round trip


def test_create_game_from_terminal_fen_reports_status():
    # Position is already stalemate -> draw straight away.
    g = new_game("7k/5Q2/6K1/8/8/8/8/8 b - - 0 1")
    assert g["status"] == "draw"


@pytest.mark.parametrize(
    "bad_fen",
    [
        "not a fen",
        "",
        "hello world this is junk",
        "8/8/8/8/8/8/8/8 w - - 0 1",  # no kings
        "4k3/8/4R3/8/8/8/8/4K3 w - - 0 1",  # side-not-to-move (black) is in check
        "P3k3/8/8/8/8/8/8/4K3 w - - 0 1",  # white pawn on the back rank
        "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR x KQkq - 0 1",  # bad turn token
        "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBN w KQkq - 0 1",  # rank with 7 squares
    ],
)
def test_create_game_invalid_fen_is_422(bad_fen):
    r = client.post("/games", json={"starting_fen": bad_fen})
    assert r.status_code == 422, (bad_fen, r.text)


# --------------------------------------------------------------------------- #
# POST /games/{game_id}/moves
# --------------------------------------------------------------------------- #


def test_legal_move_updates_state():
    g = new_game()
    gid = g["game_id"]
    r = play(gid, "e2e4")
    assert r.status_code == 200, r.text
    d = r.json()
    assert set(d.keys()) == {"game_id", "fen", "turn", "status", "legal", "move_history"}
    assert d["legal"] is True
    assert d["game_id"] == gid
    assert d["turn"] == "black"
    assert d["status"] == "in_progress"
    assert d["move_history"] == ["e2e4"]
    assert chess.Board(d["fen"]).piece_at(chess.E4) == chess.Piece(chess.PAWN, chess.WHITE)
    # GET reflects the same state.
    gd = client.get(f"/games/{gid}").json()
    assert gd["fen"] == d["fen"]
    assert gd["move_history"] == ["e2e4"]


def test_sequence_of_legal_moves():
    g = new_game()
    gid = g["game_id"]
    seq = ["e2e4", "e7e5", "g1f3", "b8c6"]
    for i, m in enumerate(seq):
        d = play(gid, m).json()
        assert d["legal"] is True
        assert d["move_history"] == seq[: i + 1]
    assert play(gid, "e2e4").json()["legal"] is False  # pawn already moved


def test_move_parses_but_illegal_leaves_board_unchanged():
    g = new_game()
    gid = g["game_id"]
    r = play(gid, "e2e5")  # a pawn cannot advance three squares
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["legal"] is False
    assert d["fen"] == START_FEN
    assert d["move_history"] == []
    assert d["turn"] == "white"
    assert client.get(f"/games/{gid}").json()["fen"] == START_FEN


def test_move_on_unknown_game_is_404():
    r = play("does-not-exist", "e2e4")
    assert r.status_code == 404


@pytest.mark.parametrize(
    "garbage",
    ["hello", "e2e9", "z9z9", "e2", "", "e2e4e5", "29e4", "e2-e4", "e9e2", "abcd", "1234"],
)
def test_unparseable_uci_is_422(garbage):
    g = new_game()
    gid = g["game_id"]
    r = play(gid, garbage)
    assert r.status_code == 422, (garbage, r.text)
    assert client.get(f"/games/{gid}").json()["fen"] == START_FEN  # unchanged


def test_missing_move_field_is_422():
    g = new_game()
    r = client.post(f"/games/{g['game_id']}/moves", json={})
    assert r.status_code == 422


# --- specific chess rules --------------------------------------------------- #


def test_castling_kingside():
    g = new_game("r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1")
    gid = g["game_id"]
    d = play(gid, "e1g1").json()
    assert d["legal"] is True
    assert d["move_history"] == ["e1g1"]
    b = chess.Board(d["fen"])
    assert b.piece_at(chess.G1) == chess.Piece(chess.KING, chess.WHITE)
    assert b.piece_at(chess.F1) == chess.Piece(chess.ROOK, chess.WHITE)
    assert b.piece_at(chess.E1) is None
    assert d["turn"] == "black"


def test_castling_through_check_is_illegal():
    # A black knight on g3 attacks f1, so White may not castle kingside through it.
    fen = "r3k2r/8/8/8/8/6n1/8/R3K2R w KQkq - 0 1"
    g = new_game(fen)
    gid = g["game_id"]
    d = play(gid, "e1g1").json()
    assert d["legal"] is False
    assert d["fen"] == fen
    assert d["move_history"] == []


def test_en_passant_capture():
    b = chess.Board()
    for u in ["e2e4", "a7a6", "e4e5", "d7d5"]:  # black's d7-d5 sets the e.p. target
        b.push_uci(u)
    g = new_game(b.fen())
    gid = g["game_id"]
    d = play(gid, "e5d6").json()
    assert d["legal"] is True
    assert d["move_history"] == ["e5d6"]
    after = chess.Board(d["fen"])
    assert after.piece_at(chess.D6) == chess.Piece(chess.PAWN, chess.WHITE)
    assert after.piece_at(chess.D5) is None  # the captured pawn is gone
    assert after.piece_at(chess.E5) is None


def test_en_passant_unavailable_is_illegal():
    # Same pawn structure, but no e.p. right -> the diagonal "capture" is illegal.
    fen = "rnbqkbnr/1pp1pppp/p7/3pP3/8/8/PPPP1PPP/RNBQKBNR w KQkq - 0 3"
    g = new_game(fen)
    gid = g["game_id"]
    d = play(gid, "e5d6").json()
    assert d["legal"] is False
    assert d["fen"] == fen


def test_promotion_to_queen():
    g = new_game("8/P3k3/8/8/8/8/4K3/8 w - - 0 1")
    gid = g["game_id"]
    d = play(gid, "a7a8q").json()
    assert d["legal"] is True
    assert d["move_history"] == ["a7a8q"]
    assert chess.Board(d["fen"]).piece_at(chess.A8) == chess.Piece(chess.QUEEN, chess.WHITE)


def test_underpromotion_to_knight():
    g = new_game("8/P3k3/8/8/8/8/4K3/8 w - - 0 1")
    gid = g["game_id"]
    d = play(gid, "a7a8n").json()
    assert d["legal"] is True
    assert chess.Board(d["fen"]).piece_at(chess.A8) == chess.Piece(chess.KNIGHT, chess.WHITE)


def test_promotion_without_piece_is_illegal():
    # "a7a8" parses as UCI but is not a legal move for a pawn that must promote.
    g = new_game("8/P3k3/8/8/8/8/4K3/8 w - - 0 1")
    gid = g["game_id"]
    d = play(gid, "a7a8").json()
    assert d["legal"] is False


def test_pinned_piece_cannot_move():
    # Black knight e7 is pinned to the black king e8 by the white rook e1.
    fen = "4k3/4n3/8/8/8/8/8/K3R3 b - - 0 1"
    g = new_game(fen)
    gid = g["game_id"]
    d = play(gid, "e7g6").json()  # moving the pinned knight is illegal
    assert d["legal"] is False
    assert d["fen"] == fen
    assert d["move_history"] == []
    # ... but the king itself may move.
    d2 = play(gid, "e8f8").json()
    assert d2["legal"] is True
    assert d2["move_history"] == ["e8f8"]


# --- terminal outcomes ------------------------------------------------------ #


def test_checkmate_black_wins_fools_mate():
    g = new_game()
    gid = g["game_id"]
    moves = ["f2f3", "e7e5", "g2g4", "d8h4"]
    d = None
    for m in moves:
        d = play(gid, m).json()
        assert d["legal"] is True, (m, d)
    assert d["status"] == "black_won"
    assert d["move_history"] == moves
    gd = client.get(f"/games/{gid}").json()
    assert gd["status"] == "black_won"
    assert gd["legal_moves"] == []


def test_checkmate_white_wins():
    # Back-rank mate: rook to e8 with the black king boxed in by its own pawns.
    g = new_game("6k1/5ppp/8/8/8/8/8/4R1K1 w - - 0 1")
    gid = g["game_id"]
    d = play(gid, "e1e8").json()
    assert d["legal"] is True
    assert d["status"] == "white_won"


def test_move_into_stalemate_is_draw():
    g = new_game("7k/8/6K1/8/8/8/8/5Q2 w - - 0 1")
    gid = g["game_id"]
    d = play(gid, "f1f7").json()
    assert d["legal"] is True
    assert d["status"] == "draw"


def test_insufficient_material_is_draw():
    g = new_game("8/8/8/4k3/8/8/8/4K3 w - - 0 1")
    assert g["status"] == "draw"


def test_threefold_repetition_is_draw():
    g = new_game()
    gid = g["game_id"]
    moves = ["g1f3", "g8f6", "f3g1", "f6g8"] * 2  # 8 plies -> start position 3rd time
    d = None
    for m in moves:
        d = play(gid, m).json()
        assert d["legal"] is True, (m, d)
    assert d["status"] == "draw"
    assert d["move_history"] == moves


def test_create_at_halfmove_99_is_in_progress():
    # 99 halfmoves since the last pawn move/capture: the 50-move rule needs 100,
    # so the game is still in progress on creation (no one-ply look-ahead).
    g = new_game("7k/8/8/8/8/8/8/R6K w - - 99 100")
    assert g["status"] == "in_progress"
    # ...and /legal-moves agrees.
    lm = client.post("/legal-moves", json={"fen": "7k/8/8/8/8/8/8/R6K w - - 99 100"}).json()
    assert lm["is_game_over"] is False


def test_fifty_move_rule_is_draw():
    g = new_game("7k/8/8/8/8/8/8/R6K w - - 98 100")  # halfmove clock near the limit
    assert g["status"] == "in_progress"
    gid = g["game_id"]
    d = play(gid, "a1a2").json()  # 99 halfmoves -> still in progress
    assert d["legal"] is True
    assert d["status"] == "in_progress"
    d = play(gid, "h8g8").json()  # 100 halfmoves -> drawn by the 50-move rule
    assert d["legal"] is True
    assert d["status"] == "draw"
    assert d["move_history"] == ["a1a2", "h8g8"]


# --------------------------------------------------------------------------- #
# GET /games/{game_id}
# --------------------------------------------------------------------------- #


def test_get_game_shape_and_legal_moves_sorted():
    g = new_game()
    gid = g["game_id"]
    r = client.get(f"/games/{gid}")
    assert r.status_code == 200
    d = r.json()
    assert set(d.keys()) == {"game_id", "fen", "turn", "status", "move_history", "legal_moves"}
    assert d["game_id"] == gid
    assert d["fen"] == START_FEN
    assert d["turn"] == "white"
    assert d["status"] == "in_progress"
    assert d["move_history"] == []
    assert len(d["legal_moves"]) == 20
    assert d["legal_moves"] == sorted(d["legal_moves"])
    assert "e2e4" in d["legal_moves"]


def test_get_unknown_game_is_404():
    assert client.get("/games/" + "0" * 32).status_code == 404


# --------------------------------------------------------------------------- #
# POST /legal-moves
# --------------------------------------------------------------------------- #


def test_legal_moves_start_position():
    r = client.post("/legal-moves", json={"fen": START_FEN})
    assert r.status_code == 200, r.text
    d = r.json()
    assert set(d.keys()) == {"fen", "legal_moves", "turn", "is_game_over"}
    assert d["fen"] == START_FEN
    assert d["turn"] == "white"
    assert d["is_game_over"] is False
    assert len(d["legal_moves"]) == 20
    assert d["legal_moves"] == sorted(d["legal_moves"])


def test_legal_moves_black_to_move():
    fen = "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq e3 0 1"
    d = client.post("/legal-moves", json={"fen": fen}).json()
    assert d["turn"] == "black"
    assert d["is_game_over"] is False


def test_legal_moves_checkmate_position():
    b = chess.Board()
    for u in ["f2f3", "e7e5", "g2g4", "d8h4"]:
        b.push_uci(u)
    d = client.post("/legal-moves", json={"fen": b.fen()}).json()
    assert d["is_game_over"] is True
    assert d["legal_moves"] == []
    assert d["turn"] == "white"


def test_legal_moves_stalemate_position():
    d = client.post("/legal-moves", json={"fen": "7k/5Q2/6K1/8/8/8/8/8 b - - 0 1"}).json()
    assert d["is_game_over"] is True
    assert d["legal_moves"] == []


@pytest.mark.parametrize("bad_fen", ["garbage", "", "8/8/8/8/8/8/8/8 w - - 0 1"])
def test_legal_moves_bad_fen_is_422(bad_fen):
    r = client.post("/legal-moves", json={"fen": bad_fen})
    assert r.status_code == 422, (bad_fen, r.text)


def test_legal_moves_missing_field_is_422():
    assert client.post("/legal-moves", json={}).status_code == 422


def test_legal_moves_is_stateless():
    # Calling it must not create a retrievable game.
    client.post("/legal-moves", json={"fen": START_FEN})
    assert client.get("/games/" + "f" * 32).status_code == 404


# --------------------------------------------------------------------------- #
# /health and /metrics
# --------------------------------------------------------------------------- #


def test_health():
    r = client.get("/health")
    assert r.status_code == 200
    d = r.json()
    assert d["status"] == "ok"
    assert isinstance(d["commit"], str) and d["commit"]


def test_metrics():
    # Generate some traffic first.
    client.get("/health")
    client.post("/games", json={})
    r = client.get("/metrics")
    assert r.status_code == 200
    assert "text/plain" in r.headers["content-type"]
    body = r.text
    assert "chess_http_requests_total" in body
    assert "chess_games" in body
