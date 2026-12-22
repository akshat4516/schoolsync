# ADR 1: how suggestions become clean tables

**Status:** accepted

**Context.** Suggestions can be quietly wrong, column names come from school files, the biggest table has 250,000 rows, and dashboards read while we rebuild. We have Python and one PostgreSQL database.

## Decisions

**1. SQL counts, Python judges.** Rows are copied into a temporary table, trimmed and tested once; checks and builds both start from it, so they can't disagree. SQL returns counts, and plain functions in `app/domain` decide. The casting patterns are defined once and turned into SQL, and a test proves Python and SQL agree.
*Not chosen:* checking rows in Python. It is simpler, but memory grows with file size.

**2. School text never becomes an SQL name.** Clean columns are named by `meaning`, from a fixed list, and tables by our own build number (`clean.b_42`). A school's column name is only ever a query parameter.
*Not chosen:* quoting school names. It is safe until someone forgets once.

**3. Every build fills a new table, published by moving a pointer.** The build, its rejected values and the pointer change commit together, so half-built data is never visible. Replaced tables are dropped 10 minutes later, so reads in progress can finish.
*Not chosen:* emptying and refilling one table (readers block); one JSONB table (not typed); swapping views (changing a column's type means dropping the view, and that lock makes readers queue).

**4. Versions are rows that can't change.** A row lock per dataset puts saves in single file, a unique constraint backs it up, and a trigger refuses updates and deletes.

**5. The job queue is a PostgreSQL table**, claimed with `SKIP LOCKED` by threads in the service. Each worker holds an advisory lock while it lives; if it dies, its job is queued again, up to three attempts.
*Not chosen:* in-memory background tasks, which are lost on restart. *In production:* the same table, with workers as separate processes.

**6. One gate for school groups.** Middleware maps the key to a group before the body is read, and `TenantScope` is the only way to look anything up by name or ID.
*Not chosen as the main guard:* row-level security, because superusers bypass it. It would be a good second layer.

**7. Activation is another pointer.** It rebuilds if raw rows have changed, compares the two builds, then switches in one transaction. We refuse if any row's number changes, not only the grand total: two changes that cancel out would still alter students' totals.

## Consequences

- 50 groups with 4 tables and a few versions is several hundred tables, which PostgreSQL handles. Old versions are never removed yet, so a retention rule comes next.
- Files ten times bigger: partition `raw_records` by group, move workers out of the API process, and build only new rows. Jobs run oldest first, so one group could delay the others; fair scheduling would fix that.
- Each check and build copies the dataset to temporary storage, so disk use rises briefly.
