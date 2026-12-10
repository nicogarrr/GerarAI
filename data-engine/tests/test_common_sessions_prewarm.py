"""Precalentado de common_sessions al arrancar: llena la cache, fail-open, no bloquea."""
import threading

from app.services import market_change as mc
from app.services import movers_cache
from tests.test_common_sessions_row_count import _seed_two_sessions, db  # noqa: F401
from tests.test_market_change_latest_by_index import _capture


def test_prewarm_fills_cache_so_first_request_runs_no_query(db):  # noqa: F811
    _seed_two_sessions(db)
    assert mc.prewarm_common_sessions(lambda: db) is True
    with _capture(db) as sql:
        result = mc.common_sessions(db)
    assert sql == []
    assert result == mc._compute_common_sessions(db)


def test_prewarm_failure_only_logs(caplog):
    def broken():
        raise RuntimeError("db down")

    with caplog.at_level("WARNING", logger=mc.logger.name):
        assert mc.prewarm_common_sessions(broken) is False
    assert "precalentado fallido" in caplog.text


def test_compute_error_is_not_cached_and_returns_false(db, monkeypatch):  # noqa: F811
    monkeypatch.setattr(mc, "_compute_common_sessions", lambda s: (_ for _ in ()).throw(RuntimeError("x")))
    assert mc.prewarm_common_sessions(lambda: db) is False
    assert movers_cache._entry_by_key == {}


def test_start_runs_in_daemon_thread_without_blocking(db, monkeypatch):  # noqa: F811
    gate, done = threading.Event(), threading.Event()

    def slow(session):
        gate.wait(2)
        done.set()
        return (None, None)

    monkeypatch.setattr(mc, "_compute_common_sessions", slow)
    thread = mc.start_common_sessions_prewarm(lambda: db)
    assert thread.daemon is True and thread.is_alive()  # el arranque no espera
    gate.set()
    thread.join(3)
    assert done.is_set()


def test_postgres_branch_sets_statement_timeout(monkeypatch):
    executed = []

    class Dialect:
        name = "postgresql"

    class Bind:
        dialect = Dialect()

    class Sess:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def get_bind(self):
            return Bind()

        def execute(self, stmt):
            executed.append(str(stmt))

    monkeypatch.setattr(mc, "_compute_common_sessions", lambda s: (None, None))
    assert mc.prewarm_common_sessions(Sess, statement_timeout_ms=1234) is True
    assert executed == ["SET LOCAL statement_timeout = 1234"]


def test_main_lifespan_starts_prewarm_only_in_production_block():
    """El cableado de main.py no lo ve ningun test de ruta: se comprueba el codigo."""
    import ast
    from pathlib import Path

    tree = ast.parse((Path(__file__).resolve().parents[1] / "main.py").read_text())
    life = next(n for n in ast.walk(tree) if isinstance(n, ast.AsyncFunctionDef) and n.name == "lifespan")
    for node in ast.walk(life):
        if isinstance(node, ast.If) and "production" in ast.unparse(node.test):
            names = {c.func.id for c in ast.walk(node) if isinstance(c, ast.Call) and isinstance(c.func, ast.Name)}
            if "start_common_sessions_prewarm" in names:
                return
    raise AssertionError("start_common_sessions_prewarm no esta en el bloque production del lifespan")
