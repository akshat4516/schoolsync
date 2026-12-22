from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

# Autocommit: a transaction exists only where the code says `with conn.transaction()`.
CONNECT_ARGS = {"autocommit": True, "row_factory": dict_row}


def create_pool(url: str, size: int) -> ConnectionPool:
    return ConnectionPool(url, min_size=1, max_size=size, kwargs=CONNECT_ARGS, open=False, timeout=30)
