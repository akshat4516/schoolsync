# On a machine with only Python 3.11+ and PostgreSQL 16:
#   make setup migrate seed run   starts the service, and   make test   runs all the tests.
# Settings come from the environment, or from .env if there is one (the environment wins).

PYTHON ?= python3
BIN := .venv/bin
ENV := $(if $(wildcard .env),$(BIN)/dotenv run --no-override --,)

.PHONY: setup migrate seed seed-term2 run test test-unit test-db test-public

setup:       ## create a virtual environment and install dependencies
	$(PYTHON) -m venv .venv
	$(BIN)/python -m pip install --quiet --disable-pip-version-check -r requirements.txt

migrate:     ## create every table the service needs
	$(ENV) $(BIN)/python -m alembic upgrade head

seed:        ## load the term 1 raw rows
	$(ENV) $(BIN)/python seed/load_seed.py

seed-term2:  ## load the rows that arrive in term 2
	$(ENV) $(BIN)/python seed/load_seed.py --term 2

run:         ## start the API on http://localhost:8000
	$(ENV) $(BIN)/python -m app

test: test-unit test-db test-public  ## every test; test-public needs migrate and seed first

test-unit:   ## the rules, without a database
	$(BIN)/python -m pytest -q tests/unit

test-db:     ## against TEST_DATABASE_URL
	$(ENV) $(BIN)/python -m pytest -q tests/db

test-public: ## tests/public against a service this starts on a free port
	$(ENV) $(BIN)/python scripts/public_tests.py
