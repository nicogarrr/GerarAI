"""connect_args por motor: el timeout idle-in-transaction es solo Postgres."""

from types import SimpleNamespace

from app.core.database import _application_name, _engine_connect_args


def test_sqlite_gets_check_same_thread_and_no_timeout():
    assert _engine_connect_args("sqlite:///./x.db", 120000) == {
        "check_same_thread": False
    }


def test_postgres_gets_idle_in_transaction_timeout():
    assert _engine_connect_args("postgresql://u:p@h/db", 120000) == {
        "options": "-c idle_in_transaction_session_timeout=120000"
    }
    assert _engine_connect_args("postgresql+psycopg://u:p@h/db", 45000) == {
        "options": "-c idle_in_transaction_session_timeout=45000"
    }


def test_timeout_zero_disables_and_other_engines_untouched():
    assert _engine_connect_args("postgresql://u:p@h/db", 0) == {}
    assert _engine_connect_args("mysql+pymysql://u:p@h/db", 120000) == {}


def test_postgres_statement_timeout_combines_with_idle():
    # A14/A11: el backend HTTP acota cada consulta (60 s en compose); el
    # idle-in-transaction no corta una consulta ACTIVA lenta.
    assert _engine_connect_args("postgresql://u:p@h/db", 120000, 60000) == {
        "options": "-c idle_in_transaction_session_timeout=120000 -c statement_timeout=60000"
    }
    assert _engine_connect_args("postgresql://u:p@h/db", 0, 60000) == {
        "options": "-c statement_timeout=60000"
    }
    # Workers (0) y sqlite quedan como antes.
    assert _engine_connect_args("postgresql://u:p@h/db", 120000, 0) == {
        "options": "-c idle_in_transaction_session_timeout=120000"
    }
    assert _engine_connect_args("sqlite:///./x.db", 120000, 60000) == {
        "check_same_thread": False
    }


def test_postgres_application_name_atribuye_la_conexion():
    # pg_stat_activity salia con application_name vacio en los 46
    # backends de produccion: imposible saber que servicio retenia.
    assert _engine_connect_args(
        "postgresql://u:p@h/db", 30000, 20000, "gerarai-http"
    ) == {
        "options": "-c idle_in_transaction_session_timeout=30000 "
        "-c statement_timeout=20000 -c application_name=gerarai-http"
    }
    # Sanitizado: nada que rompa la cadena de opciones.
    assert "application_name=gerarai-worker-sec" in _engine_connect_args(
        "postgresql://u:p@h/db", 0, 0, "GerarAI Worker/Sec;drop"
    )["options"]


def test_application_name_por_servicio():
    http = SimpleNamespace(workers_enabled=False)
    worker = SimpleNamespace(workers_enabled=True)
    assert _application_name(http, ["uvicorn", "main:app"]) == "gerarai-http"
    assert _application_name(worker, ["python", "-m", "app.workers.scheduler"]) == "gerarai-scheduler"
    assert _application_name(
        worker, ["dramatiq", "app.workers.dramatiq_app", "--threads", "4", "-Q", "sec"]
    ) == "gerarai-worker-sec"
    assert _application_name(worker, ["dramatiq", "app"]) == "gerarai-worker"
