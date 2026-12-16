# Linux / macOS / GitHub Codespaces. Windows users: .\scripts\dev.ps1 <target>
PY ?= python
VENV ?= .venv
BIN := $(VENV)/bin

.PHONY: setup seed dev demo api ui test lint db-integrity backup-test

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
