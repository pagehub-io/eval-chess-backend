# Chess API

A small FastAPI service backed by [`python-chess`](https://python-chess.readthedocs.io/).
Runs on **port 8003**. Game state lives in memory (a dict of `game_id -> board`) — no database.

## Run it

```bash
make install      # pip install -r requirements.txt
make up           # uvicorn on :8003
make test         # pytest

# or via Docker
docker compose up --build   # also :8003
```

Interactive docs: <http://localhost:8003/docs> (OpenAPI is generated from the
Pydantic models in `api/schemas.py`).

## Endpoints

| Method & path                 | Purpose |
|-------------------------------|---------|
| `POST /games`                 | Create a game. Body `{ "starting_fen"?: str }`. Invalid FEN → `422`. |
| `POST /games/{id}/moves`      | Play a UCI move. Body `{ "move": str }`. Unknown id → `404`; un-parseable UCI → `422`; parses-but-illegal → `200` with `legal: false` and the board untouched. |
| `GET /games/{id}`             | Game state + sorted `legal_moves`. Unknown id → `404`. |
| `POST /legal-moves`           | Stateless: legal moves for a FEN. Body `{ "fen": str }`. Bad FEN → `422`. |
| `GET /health`                 | `{ "status": "ok", "commit": <git short sha or "dev"> }`. |
| `GET /metrics`                | Minimal Prometheus-text metrics. |

`status` is one of `in_progress` / `white_won` / `black_won` / `draw`. Draws are
detected with python-chess's claim-aware check (`board.is_game_over(claim_draw=True)`),
so threefold repetition and the 50-move rule count, alongside stalemate, insufficient
material, and the forced fivefold / seventy-five-move conditions. `turn` is always
derived from the board.

## Layout

```
api/
  main.py      # FastAPI app + routes (the HTTP layer)
  engine.py    # python-chess wrappers: FEN/UCI parsing, turn, status, legal moves
  schemas.py   # Pydantic request/response models
tests/
  test_api.py  # endpoint tests (legal/illegal moves, castling, en passant,
               # promotion, pins, checkmate, stalemate, draws, 404/422 cases)
```
