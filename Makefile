PYTHON ?= python

.PHONY: up test
up:
	$(PYTHON) -m uvicorn api.main:app --host 0.0.0.0 --port 8003

test:
	$(PYTHON) -m pytest -q
