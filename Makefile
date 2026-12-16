# Linux / macOS / GitHub Codespaces. Windows users: .\scripts\dev.ps1 <target>
PY ?= python
VENV ?= .venv
BIN := $(VENV)/bin

.PHONY: setup seed dev demo api ui test lint db-integrity backup-test actor sleep replay redteam e2e codespaces-llm

setup:
	$(PY) -m venv $(VENV)
	$(BIN)/python -m pip install -q --upgrade pip
	$(BIN)/python -m pip install -q -e ".[dev]"
	$(BIN)/omni setup
	cd manthan-ui && npm install

seed:
	$(BIN)/omni db migrate
	$(BIN)/omni seed

api:
	$(BIN)/omni serve

ui:
	cd manthan-ui && npm run dev -- --host

# `make demo` = migrate + seed + API (background) + UI
demo: seed
	$(BIN)/omni serve & cd manthan-ui && npm run dev -- --host

dev: demo

test:
	$(BIN)/python -m pytest -q

lint:
	$(BIN)/ruff check .

db-integrity:
	$(BIN)/omni db integrity

backup-test:
	$(BIN)/omni db backup ./data/backup.sqlite3
	$(BIN)/omni db restore ./data/backup.sqlite3 --verify --target ./data/restore-check.sqlite3

# M6-M10 targets
actor:           ## the only process that may hold PayPal credentials (C1); fixture mode without them
	$(BIN)/omni worker actor

sleep:           ## one sleep/evolution cycle (R1-R4); promotion still needs a human
	$(BIN)/omni sleep

replay:          ## benchmark replay + red-team; non-zero exit on any regression
	$(BIN)/omni replay

redteam:
	$(BIN)/omni redteam

e2e:             ## full propose -> approve -> actor -> receipt flow through the HTTP API (no browser)
	$(BIN)/python -m pytest -q tests/test_governance.py -k "full_flow or tampering"

# Serve a GGUF for System One via llama.cpp (needs `llama-server` on PATH). Then run with OMNI_PROFILE=codespaces (the demo profile always uses the fixture brain).
codespaces-llm:
	@test -n "$$OMNI_GGUF" || (echo "Set OMNI_GGUF=/path/to/model.gguf"; exit 1)
	llama-server -m "$$OMNI_GGUF" --port 8080 -c 2048
