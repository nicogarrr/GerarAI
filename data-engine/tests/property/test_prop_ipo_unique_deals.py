"""Propiedad (#6777): una salida ya fijada no sigue en proximas.

El bug (RACV): sin dealID, la fila ``upcoming`` (fecha prevista) y la
``priced`` (fecha real) de la misma salida no compartian clave y quedaban
las dos: la empresa fijada seguia listada como proxima con una fecha
pasada. El fix descarta el ``upcoming`` sin dealID que casa en (simbolo,
empresa normalizada) con un ``priced``; sin empresa no hay prueba de
identidad y no se funde nada entre ``upcoming``.

Propiedades sobre listas arbitrarias de eventos:

1. La salida nunca contiene un upcoming sin dealID que case en (simbolo,
   empresa) con un priced de la propia salida/entrada.
2. Todo priced de la entrada sobrevive (mismo deal_id o misma
   (simbolo, empresa, fecha)).
3. Un upcoming sin dealID, con empresa y simbolo, que NO casa con ningun
   priced y cuya clave (simbolo, empresa, fecha) es unica, SIEMPRE
   sobrevive (no se funde de mas).
4. La salida nunca tiene mas eventos que la entrada.
5. Casar solo en simbolo (empresa vacia) NO funde.

Mutante que la rompe: quitar el bloque de descarte (el bug original) ->
cae 1 en cuanto coinciden upcoming+priced sin dealID.
"""

from __future__ import annotations

from hypothesis import example, given
from hypothesis import strategies as st

from app.services.connectors import ipo_calendar

SYMBOLS = ["RACV", "ZZZ", "ABCD", None]
COMPANIES = ["Racv Corp", "RACV Corp", " racv corp ", "Zeta", "", None]
DATES = ["2026-11-20", "2026-11-27", "2026-12-10"]

event = st.fixed_dictionaries(
    {
        "deal_id": st.one_of(st.none(), st.sampled_from(["deal-1", "deal-2"])),
        "symbol": st.sampled_from(SYMBOLS),
        "company": st.sampled_from(COMPANIES),
        "date": st.sampled_from(DATES),
        "status": st.sampled_from(["upcoming", "priced"]),
    }
)


def _norm_company(e):
    return (e["company"] or "").strip().lower()


def _key(e):
    return e.get("deal_id") or (e["symbol"], e["company"], e["date"])


# Casos fijados (auditor 6): con el perfil ci el muestreo casi nunca genera
# estas formas y los mutantes correspondientes sobrevivian por suerte.
# (a) Dos upcoming del mismo simbolo/empresa con fechas distintas y sin
#     dealID: entre upcoming NO se funde nada; un mutante que funda por
#     nombre deja uno fuera y cae el assert de supervivencia.
# (b) Upcoming CON dealID que casa nombre con un priced: la regla del fix
#     solo funde upcoming SIN dealID; un mutante que quite `not deal_id`
#     descarta este upcoming y cae el assert.
@example(
    events=[
        {
            "deal_id": None,
            "symbol": "RACV",
            "company": "Racv Corp",
            "date": "2026-11-20",
            "status": "upcoming",
        },
        {
            "deal_id": None,
            "symbol": "RACV",
            "company": "Racv Corp",
            "date": "2026-11-27",
            "status": "upcoming",
        },
    ]
)
@example(
    events=[
        {
            "deal_id": "deal-1",
            "symbol": "RACV",
            "company": "Racv Corp",
            "date": "2026-11-20",
            "status": "upcoming",
        },
        {"deal_id": None, "symbol": "RACV", "company": "Racv Corp", "date": "2026-11-27", "status": "priced"},
    ]
)
@given(events=st.lists(event, max_size=8))
def test_priced_deal_is_not_also_upcoming(events):
    result = ipo_calendar._unique_deals(events)
    priced_names = {
        (e["symbol"], _norm_company(e)) for e in result if e.get("status") == "priced" and e["symbol"]
    }
    # 1. Ningun upcoming sin dealID sobrevive contra un priced del mismo nombre.
    for e in result:
        if e.get("status") == "upcoming" and not e.get("deal_id") and e["symbol"] and _norm_company(e):
            assert (e["symbol"], _norm_company(e)) not in priced_names, e
    # 4. Nunca se inventan eventos.
    assert len(result) <= len(events)
    # 2. Todo priced sobrevive, y la fila superviviente ES la priced
    # (auditor 6): ordenar upcoming primero o sobrescribir en vez de
    # setdefault dejaria la upcoming con la misma clave y este assert cae.
    for e in events:
        if e.get("status") == "priced":
            survivors = [r for r in result if _key(r) == _key(e)]
            assert survivors, e
            assert all(r.get("status") == "priced" for r in survivors), (e, survivors)
    # Supervivencia universal: todo evento con clave unica sobrevive, salvo
    # el upcoming sin dealID fundido a proposito por la regla del fix.
    # Cubre upcoming CON dealID (cuya clave es el dealID) y pares de upcoming
    # con distinta fecha, las dos formas que el muestreo casi no genera.
    result_keys = [_key(r) for r in result]
    priced_names_in = {
        (e["symbol"], _norm_company(e)) for e in events if e.get("status") == "priced" and e["symbol"]
    }
    for e in events:
        if sum(1 for other in events if _key(other) == _key(e)) != 1:
            continue  # clave duplicada: el dedup por clave deja una
        if (
            e.get("status") == "upcoming"
            and not e.get("deal_id")
            and e["symbol"]
            and _norm_company(e)
            and (e["symbol"], _norm_company(e)) in priced_names_in
        ):
            continue  # fundida por la regla del fix
        assert _key(e) in result_keys, e
    # 5. Solo-simbolo no funde: upcoming sin dealID y empresa vacia cuya
    # clave es unica sobrevive aunque un priced tenga el mismo simbolo.
    for e in events:
        if (
            e.get("status") == "upcoming"
            and not e.get("deal_id")
            and not _norm_company(e)
            and sum(1 for other in events if _key(other) == _key(e)) == 1
        ):
            assert any(_key(r) == _key(e) for r in result), e


@given(events=st.lists(event, max_size=8))
def test_unmatched_upcoming_with_unique_key_always_survives(events):
    # 3. El fix no funde de mas: upcoming sin dealID, identidad propia
    # (empresa no vacia), sin priced del mismo nombre y clave unica -> queda.
    priced_names = {
        (e["symbol"], _norm_company(e)) for e in events if e.get("status") == "priced" and e["symbol"]
    }
    result_keys = [_key(r) for r in ipo_calendar._unique_deals(events)]
    for e in events:
        if e.get("status") != "upcoming" or e.get("deal_id"):
            continue
        name = (e["symbol"], _norm_company(e))
        if e["symbol"] and _norm_company(e) and name in priced_names:
            continue  # fundido a proposito (la regla del fix)
        if sum(1 for other in events if _key(other) == _key(e)) != 1:
            continue  # duplicado exacto de clave: el dedup por clave manda
        assert _key(e) in result_keys, e
