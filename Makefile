PORT ?= 8003

.PHONY: install up dev test docker-up docker-down clean

install:
	pip install -r requirements.txt

# Run the service on :8003
up:
	uvicorn api.main:app --host 0.0.0.0 --port $(PORT)

# Same as `up` but with autoreload, for local hacking.
dev:
	uvicorn api.main:app --host 0.0.0.0 --port $(PORT) --reload

# Run the unit tests.
test:
	python -m pytest -q

docker-up:
	docker compose up --build

docker-down:
	docker compose down

clean:
	find . -type d -name __pycache__ -prune -exec rm -rf {} + 2>/dev/null || true
	rm -rf .pytest_cache
