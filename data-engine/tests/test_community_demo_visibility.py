"""Identidad demo/E2E/prueba oculta sin opt-in, por segmentos.

La cuenta de prueba ``prueba_e2e_gerarai`` no empieza por ``e2e_`` y
salía como persona real en feed, descubrir, seguidos y listas. El
predicado es por segmento entero: ni «democracia» ni «testigo» caen.
El seed no se borra: solo deja de enseñarse sin COMMUNITY_DEMO_VISIBLE.
"""
import sqlalchemy as sa

from app.services.community_demo_visibility import (
    is_demo_author,
    is_demo_title,
    not_demo_author,
    not_demo_tenant,
    not_demo_title,
)

HIDDEN = [
    "demo_lucia", "demo", "lucia_demo", "e2e_bot", "e2e",
    "prueba_e2e_gerarai", "prueba_gerarai", "test_user", "testing-1",
    "@Prueba_E2E_GerarAI", "ana-e2e", "ana_demo_2",
]
REAL = ["nicogarrr", "democracia", "testigo", "ana_prueba", "mi_test",
        "e2emia", None, ""]


def test_is_demo_author_por_segmentos():
    for author in HIDDEN:
        assert is_demo_author(author), author
    for author in REAL:
        assert not is_demo_author(author), author


def test_not_demo_author_sql_mismo_contrato():
    eng = sa.create_engine("sqlite://")
    table = sa.table("authors", sa.column("author", sa.String))
    with eng.begin() as conn:
        conn.execute(sa.text("CREATE TABLE authors (author TEXT)"))
        conn.execute(table.insert(),
                     [{"author": a} for a in HIDDEN + REAL if a])
        conn.execute(table.insert(), [{"author": None}])
        visible = {row[0] for row in conn.execute(
            sa.select(table.c.author).where(not_demo_author(table.c.author)))}
    assert visible == {a for a in REAL if a} | {None}


HIDDEN_TITLES = [
    "E2E cartera", "[E2E] lista", "Prueba", "Lista de prueba",
    "Cartera de prueba 2", "Test 1", "test: cartera", "[prueba] x",
    "QA smoke", "Demo cartera",
]
REAL_TITLES = [
    "Cartera real", "Test de estrés de la cartera",
    "Prueba de dividendos", "Democracia y mercados", "Testigo del ciclo",
    None, "",
]


def test_is_demo_title_prueba_y_test():
    for title in HIDDEN_TITLES:
        assert is_demo_title(title), title
    for title in REAL_TITLES:
        assert not is_demo_title(title), title


def test_not_demo_title_sql_mismo_contrato():
    eng = sa.create_engine("sqlite://")
    table = sa.table("titles", sa.column("title", sa.String))
    with eng.begin() as conn:
        conn.execute(sa.text("CREATE TABLE titles (title TEXT)"))
        conn.execute(table.insert(),
                     [{"title": t} for t in HIDDEN_TITLES + REAL_TITLES if t])
        conn.execute(table.insert(), [{"title": None}])
        visible = {row[0] for row in conn.execute(
            sa.select(table.c.title).where(not_demo_title(table.c.title)))}
    assert visible == {t for t in REAL_TITLES if t} | {None}


def test_not_demo_tenant_por_flag_y_prefijo():
    eng = sa.create_engine("sqlite://")
    tenants = sa.table(
        "tenants", sa.column("id", sa.Integer),
        sa.column("external_id", sa.String), sa.column("metadata", sa.String))
    lists = sa.table("lists", sa.column("tenant_id", sa.Integer))
    with eng.begin() as conn:
        conn.execute(sa.text(
            "CREATE TABLE tenants (id INTEGER, external_id TEXT, metadata TEXT)"))
        conn.execute(sa.text("CREATE TABLE lists (tenant_id INTEGER)"))
        conn.execute(tenants.insert(), [
            {"id": 1, "external_id": "user-real", "metadata": "{}"},
            {"id": 2, "external_id": "demo-community-lucia",
             "metadata": '{"demo": true, "seed": "community-demo-v1"}'},
            {"id": 3, "external_id": "otro",
             "metadata": '{"demo":true}'},
        ])
        conn.execute(lists.insert(),
                     [{"tenant_id": i} for i in (1, 2, 3, None, 99)])
        visible = {row[0] for row in conn.execute(
            sa.select(lists.c.tenant_id).where(
                not_demo_tenant(lists.c.tenant_id)))}
    # Real, sin tenant y tenant desconocido se ven; demo no.
    assert visible == {1, None, 99}


def test_is_demo_tenant_mismo_contrato_que_sql():
    from sqlalchemy.orm import sessionmaker

    from app.services.community_demo_visibility import is_demo_tenant

    eng = sa.create_engine("sqlite://")
    tenants = sa.table(
        "tenants", sa.column("id", sa.Integer),
        sa.column("external_id", sa.String), sa.column("metadata", sa.String))
    with eng.begin() as conn:
        conn.execute(sa.text(
            "CREATE TABLE tenants (id INTEGER, external_id TEXT, metadata TEXT)"))
        conn.execute(tenants.insert(), [
            {"id": 1, "external_id": "user-real", "metadata": "{}"},
            {"id": 2, "external_id": "e2e-cuenta", "metadata": "{}"},
            {"id": 3, "external_id": "otro", "metadata": '{"demo": true}'},
        ])
    with sessionmaker(bind=eng)() as db:
        assert not is_demo_tenant(db, 1)
        assert is_demo_tenant(db, 2)
        assert is_demo_tenant(db, 3)
        # Sin tenant o desconocido: no es demo, como not_demo_tenant.
        assert not is_demo_tenant(db, None)
        assert not is_demo_tenant(db, 99)
    eng.dispose()
