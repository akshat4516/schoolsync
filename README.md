# SchoolSync: schema registry and clean-table service

School groups send the same data in different shapes. An AI model suggests what each column means; this service checks each suggestion against the real rows, saves approved designs as numbered versions, and builds typed tables from them.

- **API:** [`openapi.yaml`](openapi.yaml)
- **Why it is built this way:** [`docs/ADR.md`](docs/ADR.md)
- **Notes on the API:** [`docs/openapi-notes.md`](docs/openapi-notes.md)

## Set up and run

You need Python 3.11+ (with `venv`), PostgreSQL 16 and `make`. No Docker.

1. Create two empty databases:

   ```bash
   psql -d postgres -c "CREATE ROLE schoolsync LOGIN PASSWORD 'schoolsync'"
   createdb -O schoolsync schoolsync
   createdb -O schoolsync schoolsync_test
   ```

2. Copy the settings and change them if yours differ: `cp .env.example .env`. Real environment variables win over `.env`.
3. Install, create the tables, load the data and start the API on port 8000:

   ```bash
   make setup migrate seed run
   ```

Then, in another terminal:

```bash
curl -s -X POST http://localhost:8000/v1/tenants/green_valley/suggestions \
  -H "X-Api-Key: gv_live_7f3a9c51e2" -H "Content-Type: application/json" \
  -d @suggestions/term_1/green_valley_attendance.json
```

`make seed-term2` loads the files that arrive later in the year.

## Tests

| Command | What it runs | Needs |
| --- | --- | --- |
| `make test-unit` | The rules | Nothing |
| `make test-db` | The app against real PostgreSQL | `TEST_DATABASE_URL` |
| `make test-public` | The supplied tests, against a service it starts itself | `make migrate seed` on `DATABASE_URL` |
| `make test` | All three | Both databases |

Public tests marked `term1` skip once term 2 is loaded, and `term2` tests skip until then.

## Find your way around

| Folder | What it holds |
| --- | --- |
| `app/api/` | HTTP: the API key gate, routes, request models, errors |
| `app/domain/` | The rules, as plain functions. Nothing here touches the database |
| `app/services/` | Each operation from start to finish, including its transaction |
| `app/db/` | All the SQL |
| `app/worker.py` | Background threads that run builds |
| `migrations/` | Alembic migrations |

**To add a check:** count what it needs in `app/db/measure.py`, judge the count in `app/domain/checks.py`, and list it there as a data check (must pass) or a judgement check (a person can accept it).

## Settings

`DATABASE_URL` is required. [`app/config.py`](app/config.py) lists the rest with their defaults, such as `PORT`, `TENANTS_FILE`, `LOG_LEVEL` and `WORKER_THREADS`.

## When something goes wrong

Logs are JSON, one object per line. Every response has an `X-Request-ID` header; search the logs for it. A failed build shows a short message in `GET /jobs/{id}`, and the log line with that `job_id` has the full error.
