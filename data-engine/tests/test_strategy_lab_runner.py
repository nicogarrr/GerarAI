"""Runner del lote: panel comun, datos pendientes sin escribir, idempotencia y un veredicto por candidata."""
from __future__ import annotations

import math
from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from app.models.benchmark_price import BenchmarkPrice
from app.models.entities import Base
from app.models.strategy_lab_verdict import StrategyLabVerdict
from app.services import strategy_lab_runner as rn
from app.services.strategy_lab_candidatas import ETFS_8

D0 = date(2018, 1, 2)


@pytest.fixture(autouse=True)
def _sin_rag(monkeypatch):
    import app.services.strategy_lab_rag_export as rag
    monkeypatch.setattr(rag, "export_hook", lambda db, row: None)


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = 1
        yield session


def _dias(n):
    out, d = [], D0
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


def _sembrar(db, n=1500, *, omitir=(), tbill=True, adj_none=()):
    dias = _dias(n)
    for k, sym in enumerate(ETFS_8):
        if sym in omitir:
            continue
        for i, d in enumerate(dias):
            px = 100 * (1 + 0.0003 * i * (1 + 0.1 * k) + 0.03 * math.sin(i / (5 + k)))
            db.add(BenchmarkPrice(symbol=sym, date=d, close=Decimal(f"{px:.4f}"),
                                  adj_close=None if sym in adj_none else Decimal(f"{px:.4f}"), source="t"))
    if tbill:
        for i, d in enumerate(dias):
            if i % 10 != 9:  # huecos de un dia: se arrastran
                # DTB3 real: tipo % anual en close, adj_close NULL (lo exige
                # el validador de ingesta). Sembrarlo con adj_close era un
                # estado imposible que enmascaraba el filtro del panel.
                db.add(BenchmarkPrice(symbol="DTB3", date=d, close=Decimal("2.0"), adj_close=None,
                                      source="fred"))
    db.commit()
    return dias


def _sesiones_calendario_fixture(db, fechas, *, sin_etf=(), sin_dtb3=()):
    for dia in fechas:
        for ticker in ETFS_8:
            if (ticker, dia) not in sin_etf:
                db.add(BenchmarkPrice(symbol=ticker, date=dia, close=Decimal("100"),
                                      adj_close=Decimal("100"), source="fixture"))
        if dia not in sin_dtb3:
            db.add(BenchmarkPrice(symbol="DTB3", date=dia, close=Decimal("2"), source="fixture"))
    db.commit()


class TestCoberturaCalendario:
    @pytest.mark.parametrize("etfs_ausentes", [(), ("GLD",), ETFS_8])
    def test_una_sesion_ausente_no_es_un_cierre_de_mercado(self, db, etfs_ausentes):
        fechas = list(map(date.fromisoformat, ("2020-01-30", "2020-01-31", "2020-02-03", "2020-02-04")))
        _sesiones_calendario_fixture(db, fechas, sin_etf=[(ticker, fechas[1]) for ticker in etfs_ausentes])
        huecos = int(bool(etfs_ausentes))
        esperadas = [d for i, d in enumerate(fechas) if i != 1 or not huecos]
        resumen = rn.panel_resumen(db)
        assert rn.cargar_panel(db)["fechas"] == esperadas  # Sin cambiar la serie usada por el lote.
        assert resumen["estado"] == "listo" and resumen["faltan"] == []
        assert resumen["sesiones_comunes"] == len(esperadas)
        assert resumen["cobertura_calendario"] == {
            "bolsa": "XNYS", "estado": "medido", "desde": "2020-01-30", "hasta": "2020-02-04",
            "sesiones_esperadas": 4, "sesiones_utilizables": len(esperadas), "sesiones_faltantes": huecos,
            "sin_cierres_etf": huecos, "sin_dtb3_vigente": 0, "fechas_utilizables_fuera_de_sesion": 0,
            "muestra_faltantes": ["2020-01-31"] if huecos else [],
        }

    @pytest.mark.parametrize("incluir_festivo", [False, True])
    def test_memorial_day_no_es_hueco_y_una_barra_en_festivo_se_identifica(self, db, incluir_festivo):
        fechas = [date(2020, 5, 22), date(2020, 5, 26)]
        if incluir_festivo:
            fechas.insert(1, date(2020, 5, 25))
        _sesiones_calendario_fixture(db, fechas)
        resumen = rn.panel_resumen(db)
        assert resumen["sesiones_comunes"] == len(fechas)  # Conteo legado intacto.
        cobertura = resumen["cobertura_calendario"]
        assert cobertura["sesiones_esperadas"] == cobertura["sesiones_utilizables"] == 2
        assert cobertura["sesiones_faltantes"] == 0
        assert cobertura["fechas_utilizables_fuera_de_sesion"] == int(incluir_festivo)

    def test_distingue_dtb3_vencido_y_no_mide_la_cola_sin_observaciones(self, db):
        fechas = list(map(date.fromisoformat, (
            "2020-01-03", "2020-01-06", "2020-01-07", "2020-01-08", "2020-01-09",
            "2020-01-10", "2020-01-13", "2020-01-14", "2020-01-15",
        )))
        _sesiones_calendario_fixture(db, fechas, sin_dtb3=fechas[1:7],
                                    sin_etf=[("GLD", fechas[-1])])
        cobertura = rn.panel_resumen(db)["cobertura_calendario"]
        assert cobertura["hasta"] == "2020-01-14"
        assert cobertura["sesiones_esperadas"] == 8 and cobertura["sesiones_utilizables"] == 7
        assert cobertura["sin_cierres_etf"] == 0 and cobertura["sin_dtb3_vigente"] == 1
        assert cobertura["muestra_faltantes"] == ["2020-01-13"]  # 10/01 aún dentro de los 7 días.

    def test_sin_panel_utilizable_o_fuera_de_rango_no_inventa_cobertura(self, db):
        assert rn.panel_resumen(db)["cobertura_calendario"] == {
            "bolsa": "XNYS", "estado": "no_disponible", "motivo": "sin_fechas_utilizables",
        }
        _sesiones_calendario_fixture(db, [date(1999, 12, 30)])
        resumen = rn.panel_resumen(db)
        assert resumen["estado"] == "listo" and resumen["sesiones_comunes"] == 1
        assert resumen["cobertura_calendario"] == {
            "bolsa": "XNYS", "estado": "no_disponible", "motivo": "calendario_fuera_de_rango",
        }

    def test_festivo_al_inicio_del_rango_del_calendario(self, db):
        _sesiones_calendario_fixture(db, [date(2000, 1, 1), date(2000, 1, 4)])
        cobertura = rn.panel_resumen(db)["cobertura_calendario"]
        assert cobertura["estado"] == "medido" and cobertura["sesiones_esperadas"] == 2
        assert cobertura["muestra_faltantes"] == ["2000-01-03"]
        assert cobertura["fechas_utilizables_fuera_de_sesion"] == 1

    def test_muestra_acotada_a_cinco_sin_perder_el_conteo(self, db):
        _sesiones_calendario_fixture(db, [date(2020, 2, 3), date(2020, 2, 14)])
        cobertura = rn.panel_resumen(db)["cobertura_calendario"]
        assert cobertura["sesiones_faltantes"] == cobertura["sin_cierres_etf"] == 8
        assert cobertura["muestra_faltantes"] == [
            "2020-02-04", "2020-02-05", "2020-02-06", "2020-02-07", "2020-02-10",
        ]


class TestCargarPanel:
    def test_sin_datos_declara_todo_pendiente(self, db):
        out = rn.cargar_panel(db)
        assert out["estado"] == "datos_pendientes"
        assert out["faltan"] == [*ETFS_8, "DTB3"]

    def test_falta_un_etf_o_el_tbill(self, db):
        _sembrar(db, 300, omitir=("GLD",), tbill=False)
        out = rn.cargar_panel(db)
        assert out["estado"] == "datos_pendientes" and out["faltan"] == ["GLD", "DTB3"]

    def test_cierre_sin_ajustar_no_cuenta_como_dato(self, db):
        # Solo DTB3 (tipo, sin ajustar) se lee de close; un ETF con close
        # pero sin adj_close sigue ausente en panel y resumen.
        _sembrar(db, 300, adj_none=("TLT",))
        assert rn.cargar_panel(db)["faltan"] == ["TLT"]
        resumen = rn.panel_resumen(db)
        assert resumen["faltan"] == ["TLT"] and resumen["series"]["DTB3"]["sesiones"] == 270

    def test_dtb3_ingerido_sin_adj_close_cuenta_como_presente(self, db):
        """Regresión ingesta→panel: DTB3 entra por el camino real de FRED
        (close=% anual, adj_close=NULL) y ni cargar_panel ni panel_resumen
        pueden decir que falta. Antes ambos filtraban adj_close IS NOT NULL
        y Estrategia decía faltan=["DTB3"] aunque la tabla estuviera llena."""
        from app.services import benchmark_etf_ingest as ingest

        dias = _sembrar(db, 300, tbill=False)
        assert rn.cargar_panel(db)["faltan"] == ["DTB3"]
        assert rn.panel_resumen(db)["faltan"] == ["DTB3"]

        csv_fred = "observation_date,DTB3\n" + "".join(
            f"{d.isoformat()},4.25\n" for d in dias)
        out = ingest.ingest_dtb3(
            db, fred_fetcher=lambda start: ingest.parse_fred_csv(csv_fred),
            today=dias[-1])
        assert out["status"] == "ok" and out["series"][0]["rows_written"] == 300
        filas = db.scalars(select(BenchmarkPrice).where(
            BenchmarkPrice.symbol == "DTB3")).all()
        assert len(filas) == 300
        assert all(f.adj_close is None and f.close == Decimal("4.25") for f in filas)

        panel = rn.cargar_panel(db)
        assert panel["estado"] == "ok" and panel["fechas"] == dias
        assert panel["tipos"]["TBILL"] == [0.0425] * 300
        resumen = rn.panel_resumen(db)
        assert resumen["estado"] == "listo" and resumen["faltan"] == []
        assert resumen["sesiones_comunes"] == 300
        assert resumen["series"]["DTB3"] == {
            "sesiones": 300, "desde": dias[0].isoformat(), "hasta": dias[-1].isoformat()}

    @pytest.mark.parametrize("offset,compatible", [(-8, False), (-7, True), (0, True), (1, False)])
    def test_resumen_aplica_la_misma_ventana_dtb3_que_el_runner(self, db, offset, compatible):
        dia = _sembrar(db, 1, tbill=False)[0]
        db.add(BenchmarkPrice(symbol="DTB3", date=dia + timedelta(days=offset),
                              close=Decimal("0"), adj_close=None, source="fred"))
        db.commit()

        panel = rn.cargar_panel(db)
        resumen = rn.panel_resumen(db)
        assert resumen["series"]["DTB3"]["sesiones"] == 1
        assert resumen["estado"] == ("listo" if compatible else "datos_pendientes")
        assert resumen["faltan"] == panel.get("faltan", [])
        assert resumen["sesiones_comunes"] == len(panel.get("fechas", []))
        assert resumen["desde"] == resumen["hasta"] == (dia.isoformat() if compatible else None)

    def test_resumen_excluye_el_hueco_sin_perder_fechas_compatibles(self, db):
        dias = _sembrar(db, 12, tbill=False)
        for dia in (dias[0], dias[-1]):
            db.add(BenchmarkPrice(symbol="DTB3", date=dia, close=Decimal("2"),
                                  adj_close=None, source="fred"))
        db.commit()

        esperadas = [d for d in dias if (d - dias[0]).days <= 7 or d == dias[-1]]
        assert len(esperadas) < len(dias)
        assert rn.cargar_panel(db)["fechas"] == esperadas
        resumen = rn.panel_resumen(db)
        assert resumen["estado"] == "listo" and not resumen["faltan"]
        assert resumen["sesiones_comunes"] == len(esperadas)
        assert (resumen["desde"], resumen["hasta"]) == (dias[0].isoformat(), dias[-1].isoformat())

    def test_dtb3_se_lee_de_close_no_de_adj_close(self, db):
        # Una fila heredada con adj_close no debe mandar: el tipo es close.
        dias = _sembrar(db, 40, tbill=False)
        for d in dias:
            db.add(BenchmarkPrice(symbol="DTB3", date=d, close=Decimal("2.0"),
                                  adj_close=Decimal("99"), source="fred"))
        db.commit()
        assert rn.cargar_panel(db)["tipos"]["TBILL"] == [0.02] * 40

    def test_panel_comun_y_tbill_en_decimal(self, db):
        dias = _sembrar(db, 300)
        out = rn.cargar_panel(db)
        assert out["estado"] == "ok" and out["fechas"] == dias
        assert set(out["precios"]) == set(ETFS_8) and len(out["precios"]["SPY"]) == 300
        assert out["tipos"]["TBILL"] == [0.02] * 300
        assert out["descartadas_tbill"] == 0 and len(out["huella"]) == 64

    def test_otros_simbolos_de_la_tabla_se_ignoran(self, db):
        dias = _sembrar(db, 40)
        db.add(BenchmarkPrice(symbol="QQQ", date=dias[0], close=Decimal("1"), adj_close=Decimal("1"), source="t"))
        db.commit()
        out = rn.cargar_panel(db)
        assert out["estado"] == "ok" and set(out["precios"]) == set(ETFS_8) and len(out["fechas"]) == 40

    def test_fecha_sin_los_8_etfs_se_descarta(self, db):
        dias = _sembrar(db, 100)
        db.delete(db.scalars(select(BenchmarkPrice).where(
            BenchmarkPrice.symbol == "EEM", BenchmarkPrice.date == dias[50])).one())
        db.commit()
        out = rn.cargar_panel(db)
        assert len(out["fechas"]) == 99 and dias[50] not in out["fechas"]

    def test_hueco_largo_de_tbill_descarta_la_fecha(self, db):
        dias = _sembrar(db, 60)
        for fila in db.scalars(select(BenchmarkPrice).where(
                BenchmarkPrice.symbol == "DTB3", BenchmarkPrice.date >= dias[20],
                BenchmarkPrice.date <= dias[40])).all():
            db.delete(fila)
        db.commit()
        out = rn.cargar_panel(db)
        assert out["descartadas_tbill"] > 0
        assert all((d - dias[19]).days <= 7 or d > dias[40] for d in out["fechas"] if dias[20] <= d <= dias[40])

    def test_tbill_posterior_a_todas_las_fechas_no_vale(self, db):
        dias = _sembrar(db, 20, tbill=False)
        db.add(BenchmarkPrice(symbol="DTB3", date=dias[-1] + timedelta(days=30), close=Decimal("2"),
                              adj_close=None, source="fred"))
        db.commit()
        out = rn.cargar_panel(db)
        assert out["estado"] == "datos_pendientes" and out["faltan"] == ["fechas_comunes"]
        assert out["avisos"] == rn.AVISOS

    def test_frontera_del_hueco_de_tbill_y_conteo_exacto(self, db):
        import hashlib

        dias = [D0, D0 + timedelta(days=7), D0 + timedelta(days=8), D0 + timedelta(days=9),
                D0 + timedelta(days=20), D0 + timedelta(days=31)]
        for k, sym in enumerate(ETFS_8):
            for i, d in enumerate(dias):
                px = Decimal(100 + i + k)
                db.add(BenchmarkPrice(symbol=sym, date=d, close=px, adj_close=px, source="t"))
        for d, v in ((D0, "2.0"), (D0 + timedelta(days=30), "3.0")):
            db.add(BenchmarkPrice(symbol="DTB3", date=d, close=Decimal(v), adj_close=None, source="fred"))
        db.commit()
        out = rn.cargar_panel(db)
        # hueco 0 y 7 dias se quedan; 8, 9 y 20 se descartan (3, contados de uno en uno); tras descartar
        # se sigue: el dia 31 usa el T-bill del dia 30 (hueco 1).
        assert out["fechas"] == [dias[0], dias[1], dias[5]]
        assert out["descartadas_tbill"] == 3 and out["avisos"] == rn.AVISOS
        assert out["tipos"]["TBILL"] == [0.02, 0.02, 0.03]
        esperado = hashlib.sha256("|".join([
            "lote_runner_v1",
            *(f"{s}:{','.join(repr(float(v)) for v in out['precios'][s])}" for s in ETFS_8),
            ",".join(repr(v) for v in out["tipos"]["TBILL"]),
            ",".join(d.isoformat() for d in out["fechas"])]).encode()).hexdigest()
        assert out["huella"] == esperado

    def test_huella_cambia_con_los_datos(self, db):
        _sembrar(db, 120)
        h1 = rn.cargar_panel(db)["huella"]
        fila = db.scalars(select(BenchmarkPrice).where(BenchmarkPrice.symbol == "SPY")).first()
        fila.adj_close = fila.adj_close + Decimal("1")
        db.commit()
        assert rn.cargar_panel(db)["huella"] != h1


class TestEjecutarLote:
    def test_sin_datos_no_escribe(self, db):
        out = rn.ejecutar_lote(db, 1)
        assert out["estado"] == "datos_pendientes" and out["veredictos"] == []
        assert db.scalar(select(func.count()).select_from(StrategyLabVerdict)) == 0

    def test_un_veredicto_por_candidata_e_idempotente(self, db):
        _sembrar(db, 1500)
        out = rn.ejecutar_lote(db, 1, seed=3)
        assert out["estado"] == "ok" and out["n_sesiones"] == 1500
        assert [v["estrategia"] for v in out["veredictos"]] == [
            "hmp04_erc_filtro12m", "hmp09_erc_filtro12m_vol10", "benchmark_spy_vol10"]
        assert all(v["creada"] for v in out["veredictos"])
        filas = db.scalars(select(StrategyLabVerdict).order_by(StrategyLabVerdict.id)).all()
        assert len(filas) == 3 and len({f.dedupe_key for f in filas}) == 3
        assert all(f.as_of is not None and f.as_of.date() == _dias(1500)[-1] for f in filas)
        lote = filas[0].raw["lote"]
        assert lote["metodo"] == "lote_v1" and lote["contador_total"] == out["contador_total"]
        assert lote["coste_lado_bp"] == pytest.approx(10.0)
        assert any("Datos de uso personal" in a for a in out["avisos"])
        again = rn.ejecutar_lote(db, 1, seed=3)
        assert not any(v["creada"] for v in again["veredictos"])
        assert db.scalar(select(func.count()).select_from(StrategyLabVerdict)) == 3
        otra_semilla = rn.ejecutar_lote(db, 1, seed=4)
        assert all(v["creada"] for v in otra_semilla["veredictos"])

    def test_holdout_no_se_usa_en_la_exploracion(self, db):
        _sembrar(db, 1500)
        assert rn.HOLDOUT_SESSIONS != 300
        out = rn.ejecutar_lote(db, 1, holdout=300)
        assert out["estado"] == "ok" and out["run_key"].endswith("seed=0|h=300")
        fila = db.scalars(select(StrategyLabVerdict)).first()
        assert fila.raw["lote"]["fin_exploracion"] == 1500 - 300

    def test_el_holdout_llega_a_run_lote(self, db, monkeypatch):
        _sembrar(db, 1500)
        vistos = {}
        real = rn.run_lote

        def espia(*a, **k):
            vistos.update(k)
            return real(*a, **k)

        monkeypatch.setattr(rn, "run_lote", espia)
        rn.ejecutar_lote(db, 1, holdout=300, seed=7)
        assert vistos["holdout"] == 300 and vistos["seed"] == 7

    def test_avisos_del_lote_se_guardan_en_el_veredicto(self, db, monkeypatch):
        _sembrar(db, 1500)
        real = rn.run_lote

        def con_aviso(*a, **k):
            return {**real(*a, **k), "avisos": ["aviso-del-lote", "aviso-del-lote"]}

        monkeypatch.setattr(rn, "run_lote", con_aviso)
        rn.ejecutar_lote(db, 1)
        for fila in db.scalars(select(StrategyLabVerdict)).all():
            assert fila.avisos.count("aviso-del-lote") == 1

    def test_candidata_sin_muestra_se_guarda_no_calculable(self, db):
        _sembrar(db, 700)
        out = rn.ejecutar_lote(db, 1, holdout=504)
        assert all(v["veredicto"] in (None, "no_calculable") for v in out["veredictos"])
        fila = db.scalars(select(StrategyLabVerdict).where(
            StrategyLabVerdict.strategy_key == "hmp04_erc_filtro12m")).one()
        assert fila.raw["lote"]["estado_candidata"] == "muestra_insuficiente"
        assert fila.dsr is None


class TestVeredictoVigente:
    """Corrida programada: sin sesion nueva no recalcula; con sesion nueva, si.

    Regresion 2026-12-20: el lote era semanal (martes) y desplegar en
    domingo dejaba Estrategia sin veredicto con las series ya en BD.
    Ahora corre a diario y al arrancar, y este atajo es lo que hace
    barato encolarlo siempre: vigente = ya_calculado sin run_lote.
    """

    def test_sin_sesion_nueva_devuelve_vigente_sin_recalcular(self, db, monkeypatch):
        _sembrar(db, 1500)
        primera = rn.ejecutar_lote(db, 1)
        assert primera["estado"] == "ok"
        monkeypatch.setattr(rn, "run_lote", lambda *a, **k: (_ for _ in ()).throw(
            AssertionError("no debe recalcular sin sesion nueva")))
        segunda = rn.ejecutar_lote(db, 1)
        assert segunda["estado"] == "ya_calculado"
        assert [v["estrategia"] for v in segunda["veredictos"]] == [
            "hmp04_erc_filtro12m", "hmp09_erc_filtro12m_vol10", "benchmark_spy_vol10"]
        assert not any(v["creada"] for v in segunda["veredictos"])
        assert db.scalar(select(func.count()).select_from(StrategyLabVerdict)) == 3

    def test_sesion_nueva_en_bd_rejuzga_y_crea_veredictos(self, db):
        dias = _sembrar(db, 1500)
        assert rn.ejecutar_lote(db, 1)["estado"] == "ok"
        # Una sesion mas en las 9 series (como la ingesta diaria): el
        # corte avanza y el atajo deja de aplicar.
        siguiente = dias[-1] + timedelta(days=3)
        for sym in ETFS_8:
            db.add(BenchmarkPrice(symbol=sym, date=siguiente, close=Decimal("101"),
                                  adj_close=Decimal("101"), source="t"))
        db.add(BenchmarkPrice(symbol="DTB3", date=siguiente, close=Decimal("2.0"),
                              adj_close=None, source="fred"))
        db.commit()
        out = rn.ejecutar_lote(db, 1)
        assert out["estado"] == "ok" and out["n_sesiones"] == 1501
        assert all(v["creada"] for v in out["veredictos"])
        assert db.scalar(select(func.count()).select_from(StrategyLabVerdict)) == 6

    def test_manual_forzado_rejuzga_por_huella_aunque_vigente(self, db):
        _sembrar(db, 1500)
        rn.ejecutar_lote(db, 1)
        # Correccion de un cierre ya guardado: mismo corte, huella nueva.
        fila = db.scalars(select(BenchmarkPrice).where(
            BenchmarkPrice.symbol == "SPY").order_by(BenchmarkPrice.date.desc())).first()
        fila.adj_close = Decimal("999")
        db.commit()
        assert rn.ejecutar_lote(db, 1)["estado"] == "ya_calculado"
        forzada = rn.ejecutar_lote(db, 1, forzar=True)
        assert forzada["estado"] == "ok" and all(v["creada"] for v in forzada["veredictos"])


def test_run_key_y_dedupe_usan_el_tenant_dado(db):
    from app.services.strategy_lab_verdicts import _dedupe_key

    _sembrar(db, 1500)
    out = rn.ejecutar_lote(db, 1)
    for fila in db.scalars(select(StrategyLabVerdict)).all():
        assert fila.tenant_id == 1
        assert fila.dedupe_key == _dedupe_key(1, f"{out['run_key']}|{fila.strategy_key}")
