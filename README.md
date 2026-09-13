# Chess API

Requires Python 3.11+. Install dependencies with `python -m pip install -r requirements.txt`,
then run `make up` to serve on port 8003. Interactive API docs are at
http://localhost:8003/docs. Run `make test` for the endpoint tests.

Alternatively, run `docker compose up --build` to serve on port 8003.

Games live in process memory and reset when the service restarts. Run a single
worker so all requests share the same games. Draw status includes claimable
threefold repetition. Fifty-move draws begin at 100 completed halfmoves without
a pawn move or capture; a prospective claim at halfmove 99 remains in progress.
Move acceptance follows the board's
legal moves even when a draw is claimable. FEN responses use python-chess's
canonical serialization. `/metrics` exposes Prometheus request and game counts.
