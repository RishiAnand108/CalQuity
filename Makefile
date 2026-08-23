.DEFAULT_GOAL := help
PY ?= python

.PHONY: help setup fixture data run web test lint fmt evals clean

help:
	@echo "setup    Install Python and web dependencies"
	@echo "fixture  Rebuild the synthetic fixture pack"
	@echo "data     Rebuild docs.sqlite and ops.sqlite from data/pack/"
	@echo "run      Serve the API and the built front end on :8000"
	@echo "web      Front-end dev server with hot reload"
	@echo "test     Run the unit and access-control tests"
	@echo "lint     ruff check + format check"
	@echo "evals    Run the golden question set and print the pass table"

setup:
	$(PY) -m pip install -r requirements-dev.txt
	npm --prefix web install

fixture:
	$(PY) fixtures/build_fixture_pack.py

# Uses the real pack if data/pack/ holds one, and falls back to the synthetic fixture
# if it is empty, so a clean clone is runnable either way.
data:
	$(PY) -m ingest.prepare_pack
	$(PY) -m ingest.workbook_loader
	$(PY) -m ingest.pdf_chunker

run:
	npm --prefix web run build
	$(PY) -m uvicorn app.main:app --reload --port 8000

web:
	npm --prefix web run dev

test:
	$(PY) -m pytest

lint:
	$(PY) -m ruff check .
	$(PY) -m ruff format --check .

fmt:
	$(PY) -m ruff format .
	$(PY) -m ruff check --fix .

evals:
	$(PY) evals/run_evals.py

clean:
	rm -rf .pytest_cache .ruff_cache web/dist data/*.sqlite
	find . -name __pycache__ -type d -prune -exec rm -rf {} +
