"""0139: market_prices.volume INTEGER -> BIGINT.

Contratos fijados:
- el upgrade admite volumenes > int32 (dato real de la fuente; INTEGER
  abortaba el INSERT con NumericValueOutOfRange);
- el downgrade cierra en fallo si existen filas > int32 (volver a INTEGER
  exigiria borrarlas o truncarlas: decision humana, nunca silenciosa);
- el downgrade revierte el tipo cuando no hay filas grandes.
"""

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from sqlalchemy import BigInteger, Integer, create_engine, inspect, text

DATA_ENGINE_DIR = Path(__file__).resolve().parents[1]
REVISION_0138 = "0138_facts_tenant_company_idx"
REVISION_0139 = "0139_market_price_volume_bigint"

BIG_VOLUME = 3_000_000_000  # > 2^31: dato real en series antiguas de yfinance


def _alembic_result(database_url: str, *args: str) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "DATABASE_URL": database_url}
    return subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=DATA_ENGINE_DIR,
        env=env,
        capture_output=True,
        text=True,
        timeout=180,
    )


def _alembic(database_url: str, *args: str) -> None:
    result = _alembic_result(database_url, *args)
    assert result.returncode == 0, result.stderr


def _volume_type(database_url: str):
    engine = create_engine(database_url)
    try:
        columns = inspect(engine).get_columns("market_prices")
        return next(c["type"] for c in columns if c["name"] == "volume")
    finally:
        engine.dispose()


def _seed_big_volume(database_url: str) -> None:
    engine = create_engine(database_url)
    try:
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO companies (ticker, name, exchange, currency, sector, industry,"
                    " company_type, valuation_model, special_sources, special_risks, factor_tags,"
                    " created_at, updated_at)"
                    " VALUES ('SEED139', 'Seed Volume Co', 'NASDAQ', 'USD', 'Unknown',"
                    " 'Unknown', 'operating', 'dcf', '[]', '[]', '[]',"
                    " '2024-05-01 00:00:00', '2024-05-01 00:00:00')"
                )
            )
            company_id = conn.execute(
                text("SELECT id FROM companies WHERE ticker = 'SEED139'")
            ).scalar_one()
            conn.execute(
                text(
                    "INSERT INTO market_prices (company_id, date, open, high, low, close,"
                    " adj_close, volume, source, created_at, updated_at)"
                    " VALUES (:cid, '2006-01-03', 1, 1, 1, 1, 1, :vol, 'yfinance',"
                    " '2024-05-01 00:00:00', '2024-05-01 00:00:00')"
                ),
                {"cid": company_id, "vol": BIG_VOLUME},
            )
    finally:
        engine.dispose()


def _db_url(tmp: str) -> str:
    return f"sqlite:///{Path(tmp) / 'test.db'}"


def test_upgrade_admite_volumen_mayor_que_int32():
    tmp = tempfile.mkdtemp()
    try:
        url = _db_url(tmp)
        _alembic(url, "upgrade", REVISION_0138)
        _seed_big_volume(url)
        _alembic(url, "upgrade", REVISION_0139)

        assert isinstance(_volume_type(url), BigInteger)
        engine = create_engine(url)
        try:
            with engine.connect() as conn:
                stored = conn.execute(
                    text("SELECT volume FROM market_prices WHERE company_id ="
                         " (SELECT id FROM companies WHERE ticker = 'SEED139')")
                ).scalar_one()
        finally:
            engine.dispose()
        assert stored == BIG_VOLUME
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_downgrade_cierra_en_fallo_con_filas_grandes():
    tmp = tempfile.mkdtemp()
    try:
        url = _db_url(tmp)
        _alembic(url, "upgrade", REVISION_0139)
        _seed_big_volume(url)

        result = _alembic_result(url, "downgrade", REVISION_0138)
        assert result.returncode != 0
        assert "Downgrade 0139 abortado" in result.stderr
        # Nada parcial: la columna sigue en BIGINT.
        assert isinstance(_volume_type(url), BigInteger)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_downgrade_revierte_sin_filas_grandes():
    tmp = tempfile.mkdtemp()
    try:
        url = _db_url(tmp)
        _alembic(url, "upgrade", REVISION_0139)
        _alembic(url, "downgrade", REVISION_0138)
        assert isinstance(_volume_type(url), Integer)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
