"""Pool de BD saturado: 503 reintentable con Retry-After, no 500.

sqlalchemy.exc.TimeoutError salta al agotar db_pool_timeout esperando una
conexion. Antes caia en el handler generico (500) tras hasta 30 s de
espera, cuando el cliente web ya habia declarado su timeout (8/15 s) y
reintentado apilando otra peticion sobre el pool saturado.
"""

import asyncio
import json
from types import SimpleNamespace

from sqlalchemy.exc import TimeoutError as SQLAlchemyPoolTimeoutError

from main import app, db_pool_timeout_handler


def test_pool_timeout_handler_responde_503_con_retry_after():
    request = SimpleNamespace(url=SimpleNamespace(path="/api/news"))
    response = asyncio.run(
        db_pool_timeout_handler(
            request, SQLAlchemyPoolTimeoutError("QueuePool limit reached")
        )
    )
    assert response.status_code == 503
    assert response.headers["retry-after"] == "2"
    assert json.loads(response.body)["detail"] == "Database busy; try again shortly."
    # Sin detalle interno (limites del pool, SQL) en la respuesta.
    assert b"QueuePool" not in response.body


def test_handler_registrado_para_timeout_de_pool():
    assert app.exception_handlers[SQLAlchemyPoolTimeoutError] is db_pool_timeout_handler
