"""Identidad demo/E2E/prueba oculta sin opt-in, por segmentos.

La cuenta de prueba ``prueba_e2e_gerarai`` no empieza por ``e2e_`` y
salía como persona real en feed, descubrir, seguidos y listas. El
predicado es por segmento entero: ni «democracia» ni «testigo» caen.
El seed no se borra: solo deja de enseñarse sin COMMUNITY_DEMO_VISIBLE.
"""
import sqlalchemy as sa

from app.services.community_demo_visibility import (
    is_demo_author,
    not_demo_author,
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
