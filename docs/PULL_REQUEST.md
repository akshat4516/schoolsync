# Schema registry and clean-table service

## What it does

Implements all of `openapi.yaml`, including the activate and rollback bonus. Suggestions are checked against the raw rows, approved designs become versions that can't change, and builds produce typed tables where every raw row is either loaded or rejected with a reason.

Good places to start reading: `app/domain/checks.py`, `app/db/stage.py`, `app/db/clean_tables.py`, then `docs/ADR.md`.

## How to test it

Follow the README, then run `make test`. For term 2, run `make seed-term2` and then `make test-public`.

## Assumptions

- Where the brief and `openapi.yaml` differ, I followed `openapi.yaml`.
- Renaming a required column doesn't count as removing it, so a rename alone doesn't need a person.
- Month names in `DD-Mon-YYYY` must be written like `Jul`.
- Activation is slightly stricter than the contract: it refuses if any row's number changes, even when the grand total doesn't.
- Sunrise's exam dates fit both day-first and month-first. Their other files are clearly day-first, but the service still asks a person.

## What I would do next

- A retention rule for old versions, and row-level security as a second layer between school groups.
- Separate worker processes, with fair scheduling between school groups.
- Metrics for build times and rejection rates.
