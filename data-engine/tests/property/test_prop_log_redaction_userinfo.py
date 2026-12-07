"""Propiedades (5a060a734, 32cbb547b): la clave del userinfo nunca sobrevive.

El bug: el enmascarado de ``esquema://usuario:clave@host`` era una regex con
cuantificadores anidados (~16 s con 100 KB, ReDoS cuadratico) y, antes aun,
con limites de longitud de usuario y clave: una clave larga NO se enmascaraba
y quedaba legible en docker logs. El fix es un barrido lineal con str.find
sin limite de usuario ni de clave.

Propiedades de mask_userinfo y redact:

1. Secreto: la clave NUNCA aparece en la salida, con cualquier longitud de
   usuario (0..40; el limite viejo era 20) y clave (1..64, con bordes 63/64
   forzados por @example), y con keep_user en ambos valores.
2. Conservacion: esquema y host sobreviven; con keep_user el usuario tambien;
   con keep_user=False el usuario DESAPARECE (``esquema://[REDACTED]@``).
3. Idempotencia de redact: redact(redact(s)) == redact(s) sobre texto con
   secretos incrustados.
4. Texto sin ``esquema://`` se devuelve intacto.
5. Dos URLs en el mismo texto: las DOS claves se enmascaran.
6. Delimitadores en la clave: con ``@`` se enmascara la parte visible como
   clave (lo anterior al primer ``@``); con ``/`` o espacio el tramo ya no es
   userinfo valido y el texto se deja intacto (no se enmascara a medias).

Mutante que la rompe: reintroducir un limite (p. ej. enmascarar solo claves
de <= 20 caracteres) viola 1 con claves de 21+ (los bordes 63/64 lo fijan);
enmascarar solo la PRIMERA URL viola 5; conservar siempre el usuario viola 2.
"""

from __future__ import annotations

from hypothesis import example, given
from hypothesis import strategies as st

from app.core.log_redaction import REDACTED, mask_userinfo, redact

scheme = st.from_regex(r"[a-z][a-z0-9+.-]{0,9}", fullmatch=True)
user = st.from_regex(r"u[a-z0-9]{0,39}", fullmatch=True) | st.just("")
password = st.from_regex(r"pw[A-Za-z0-9._~-]{1,62}", fullmatch=True)
host = st.from_regex(r"h[a-z0-9.]{1,12}", fullmatch=True)


# Bordes fijados (auditor 6): usuario de mas de 20 caracteres (el limite
# viejo) y claves de 63 y 64 caracteres (el borde alto del generador).
@example("postgres", "u" * 25, "pw" + "x" * 40, "h1", False)
@example("redis", "u1", "p" * 63, "h2", True)
@example("redis", "u1", "p" * 64, "h2", False)
@given(scheme, user, password, host, st.booleans())
def test_password_never_survives_masking(sch, usr, pwd, hst, keep_user):
    text = f"{sch}://{usr}:{pwd}@{hst}/ruta?q=1"
    out = mask_userinfo(text, keep_user=keep_user, redacted=REDACTED)
    assert pwd not in out
    assert f"{sch}://" in out and f"@{hst}/ruta?q=1" in out
    if keep_user and usr:
        assert f"://{usr}:" in out
    if not keep_user and usr:
        # Con keep_user=False el usuario DESAPARECE: esquema://[REDACTED]@.
        assert f"://{usr}:" not in out
        assert f"://{REDACTED}@" in out
    # Idempotente: re-enmascarar no cambia nada.
    assert mask_userinfo(out, keep_user=keep_user, redacted=REDACTED) == out


@given(scheme, user, password, host)
def test_full_redact_never_leaks_userinfo_password(sch, usr, pwd, hst):
    text = f"GET {sch}://{usr}:{pwd}@{hst}/x fallo con 500"
    out = redact(text)
    assert pwd not in out
    assert redact(out) == out


@given(scheme, user, password, host, scheme, user, password, host, st.booleans())
def test_two_urls_in_one_text_both_masked(s1, u1, p1, h1, s2, u2, p2, h2, keep_user):
    # Dos secretos en el mismo mensaje (p. ej. una traza con request y
    # redirect): un barrido que pare tras la primera URL dejaria la segunda
    # clave legible.
    text = f"uno {s1}://{u1}:{p1}@{h1}/a y dos {s2}://{u2}:{p2}@{h2}/b"
    out = mask_userinfo(text, keep_user=keep_user, redacted=REDACTED)
    assert f":{p1}@" not in out, "primera clave visible"
    assert f":{p2}@" not in out, "segunda clave visible"


# Claves con delimitadores (auditor 6). En una URL real ``@``, ``/`` y el
# espacio CIERRAN el userinfo, asi que:
# - con ``@``: lo anterior al primer ``@`` se enmascara como clave; el resto
#   ya es host/ruta visible por definicion de URL.
# - con ``/`` o espacio: el tramo no tiene forma ``user:clave@`` y NO se
#   toca (enmascarar a medias corromperia el mensaje).
@given(
    scheme,
    user,
    st.from_regex(r"pw[A-Za-z0-9._~-]{4,10}", fullmatch=True),
    st.from_regex(r"[A-Za-z0-9._~-]{1,8}", fullmatch=True),
    host,
)
def test_password_with_at_sign_masks_the_secret_head(sch, usr, head, tail, hst):
    text = f"{sch}://{usr}:{head}@{tail}@{hst}/ruta"
    out = mask_userinfo(text, keep_user=False, redacted=REDACTED)
    assert f":{head}@" not in out, "la parte visible como clave sobrevive"
    assert f"@{hst}/ruta" in out


@given(
    scheme,
    user,
    st.from_regex(r"pw[A-Za-z0-9._~-]{4,10}", fullmatch=True),
    st.sampled_from(["/", " "]),
    st.from_regex(r"[A-Za-z0-9._~-]{1,8}", fullmatch=True),
    host,
)
def test_password_with_slash_or_space_is_not_valid_userinfo(sch, usr, head, delim, tail, hst):
    text = f"{sch}://{usr}:{head}{delim}{tail}@{hst}/ruta"
    out = mask_userinfo(text, keep_user=False, redacted=REDACTED)
    # Sin forma userinfo completa no se enmascara a medias: texto intacto.
    assert out == text


@given(st.text(alphabet=st.characters(blacklist_characters=":"), max_size=64))
def test_text_without_scheme_is_untouched(text):
    # Sin "://" no hay userinfo que enmascarar.
    assert mask_userinfo(text, keep_user=False, redacted=REDACTED) == text
