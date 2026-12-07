"""Propiedades (5a060a734, 32cbb547b): la clave del userinfo nunca sobrevive.

El bug: el enmascarado de ``esquema://usuario:clave@host`` era una regex con
cuantificadores anidados (~16 s con 100 KB, ReDoS cuadratico) y, antes aun,
con limites de longitud de usuario y clave: una clave larga NO se enmascaraba
y quedaba legible en docker logs. El fix es un barrido lineal con str.find
sin limite de usuario ni de clave.

Propiedades de mask_userinfo y redact:

1. Secreto: la clave NUNCA aparece en la salida, con cualquier longitud de
   usuario (0..24) y clave (1..64), y con keep_user en ambos valores.
2. Conservacion: esquema y host sobreviven; con keep_user el usuario tambien.
3. Idempotencia de redact: redact(redact(s)) == redact(s) sobre texto con
   secretos incrustados.
4. Texto sin ``esquema://`` se devuelve intacto.

Mutante que la rompe: reintroducir un limite (p. ej. enmascarar solo claves
de <= 20 caracteres) viola 1 con claves de 21+.
"""
from __future__ import annotations

from hypothesis import given
from hypothesis import strategies as st

from app.core.log_redaction import REDACTED, mask_userinfo, redact

scheme = st.from_regex(r"[a-z][a-z0-9+.-]{0,9}", fullmatch=True)
user = st.from_regex(r"u[a-z0-9]{0,23}", fullmatch=True) | st.just("")
password = st.from_regex(r"pw[A-Za-z0-9._~-]{1,62}", fullmatch=True)
host = st.from_regex(r"h[a-z0-9.]{1,12}", fullmatch=True)


@given(scheme, user, password, host, st.booleans())
def test_password_never_survives_masking(sch, usr, pwd, hst, keep_user):
    text = f"{sch}://{usr}:{pwd}@{hst}/ruta?q=1"
    out = mask_userinfo(text, keep_user=keep_user, redacted=REDACTED)
    assert pwd not in out
    assert f"{sch}://" in out and f"@{hst}/ruta?q=1" in out
    if keep_user and usr:
        assert f"://{usr}:" in out
    # Idempotente: re-enmascarar no cambia nada.
    assert mask_userinfo(out, keep_user=keep_user, redacted=REDACTED) == out


@given(scheme, user, password, host)
def test_full_redact_never_leaks_userinfo_password(sch, usr, pwd, hst):
    text = f"GET {sch}://{usr}:{pwd}@{hst}/x fallo con 500"
    out = redact(text)
    assert pwd not in out
    assert redact(out) == out


@given(st.text(alphabet=st.characters(blacklist_characters=":"), max_size=64))
def test_text_without_scheme_is_untouched(text):
    # Sin "://" no hay userinfo que enmascarar.
    assert mask_userinfo(text, keep_user=False, redacted=REDACTED) == text
