"""Contrato de la plantilla de producción con docker-compose.prod.yml.

Cada variable que el compose de producción exige con `${VAR:?...}` tiene que
estar en `.env.production.example`: si falta, quien copia la plantilla tal
cual se encuentra el compose sin arrancar y sin saber qué poner.
"""

import re
from pathlib import Path

ROOT = Path(__file__).parents[2]
COMPOSE = ROOT / "docker-compose.prod.yml"
EXAMPLE = ROOT / ".env.production.example"


def _required_in_compose() -> set[str]:
    return set(re.findall(r"\$\{([A-Z][A-Z0-9_]*):\?", COMPOSE.read_text(encoding="utf-8")))


def _declared_in_example() -> set[str]:
    text = EXAMPLE.read_text(encoding="utf-8")
    return set(re.findall(r"^#?\s*([A-Z][A-Z0-9_]*)=", text, re.MULTILINE))


def test_compose_prod_tiene_variables_obligatorias():
    # Si esto falla, el patrón ha dejado de reconocer el compose y el test
    # de abajo no comprobaría nada.
    assert "REDIS_PASSWORD" in _required_in_compose()


def test_plantilla_declara_todas_las_obligatorias_del_compose():
    missing = sorted(_required_in_compose() - _declared_in_example())
    assert not missing, f"Faltan en .env.production.example: {missing}"


def test_redis_password_de_la_plantilla_no_trae_un_valor_inventado():
    # Vacía a propósito: el compose se para con su mensaje («Define
    # REDIS_PASSWORD en .env.production») en vez de arrancar con una clave
    # de ejemplo conocida.
    text = EXAMPLE.read_text(encoding="utf-8")
    assert re.search(r"^REDIS_PASSWORD=$", text, re.MULTILINE)


# Interruptores que docker-compose.prod.yml interpola (o que el proceso lee
# en producción) y que no son knobs de pool, hilos ni RAG. Cada uno tiene
# que estar asignado en la plantilla que el operador copia.
_PROD_OPERATIONAL = (
    "FRONTEND_DOMAIN",
    "GLOBAL_ALERT_OWNER_USER_ID",
    "WEB_PUSH_ENABLED",
    "VAPID_PUBLIC_KEY",
    "VAPID_PRIVATE_KEY",
    "VAPID_SUBJECT",
    "WEB_PUSH_TIMEOUT_SECONDS",
    "LLM_MODEL_OVERRIDES",
    "SECOND_ORDER_LLM_ENABLED",
    "THESIS_NARRATIVE_LLM_ENABLED",
    "THESIS_GO_ENABLED",
    "THESIS_GO_BASE_URL",
    "THESIS_GO_MODEL",
    "THESIS_GO_API_KEY",
    "THESIS_SWEEP_AUTOPUBLISH",
    "THESIS_UNIVERSE_SWEEP_LIMIT",
    "THESIS_UNIVERSE_SWEEP_TENANTS",
    "OPENROUTER_MODEL",
    "APP_VERSION",
    "DATA_SOURCES_TOKEN",
    "ERROR_TRACKING_DSN",
    "ERROR_TRACKING_ENVIRONMENT",
)

_FRONTEND_OPERATIONAL = (
    "SIGNUP_AUTO_APPROVE",
    "ALLOW_AUTO_APPROVE",
    "AUTO_APPROVE_MAX_PER_HOUR",
    "SIGNUP_MAX_PER_IP_PER_HOUR",
    "SIGNUP_MAX_APPROVED_PER_IP_PER_HOUR",
    "SIGNUP_MIN_FORM_AGE_MS",
    "SIGNUP_MAX_FORM_AGE_MS",
    "APP_BUILD_SHA",
    "SITE_TRUSTED_HOSTS",
)

# Secretos: la plantilla los deja vacíos. Un valor de ejemplo sería público.
_BLANK_SECRETS = ("VAPID_PRIVATE_KEY", "THESIS_GO_API_KEY", "DATA_SOURCES_TOKEN", "ERROR_TRACKING_DSN")


def _assigned(path: Path) -> set[str]:
    text = path.read_text(encoding="utf-8")
    return set(re.findall(r"^#?\s*([A-Z][A-Z0-9_]*)=", text, re.MULTILINE))


def test_plantilla_documenta_interruptores_operativos_del_compose():
    missing = sorted(set(_PROD_OPERATIONAL) - _assigned(EXAMPLE))
    assert not missing, f"Faltan en .env.production.example: {missing}"
    local = _assigned(ROOT / "docker.env.example")
    missing_local = sorted(set(_PROD_OPERATIONAL) - local)
    assert not missing_local, f"Faltan en docker.env.example: {missing_local}"


def test_plantilla_frontend_documenta_la_puerta_de_altas():
    frontend = ROOT / ".env.frontend.production.example"
    missing = sorted(set(_FRONTEND_OPERATIONAL) - _assigned(frontend))
    assert not missing, f"Faltan en .env.frontend.production.example: {missing}"
    # El .env local del frontend es docker.env.example. APP_BUILD_SHA solo
    # lo consume el build de la imagen (docker-compose.frontend.yml).
    local = _assigned(ROOT / "docker.env.example")
    missing_local = sorted(set(_FRONTEND_OPERATIONAL) - {"APP_BUILD_SHA"} - local)
    assert not missing_local, f"Faltan en docker.env.example: {missing_local}"


def test_plantillas_dejan_vacios_los_secretos_nuevos():
    for name in ("docker.env.example", ".env.production.example"):
        text = (ROOT / name).read_text(encoding="utf-8")
        for var in _BLANK_SECRETS:
            assert re.search(rf"^{var}=$", text, re.MULTILINE), f"{name}: {var} no está vacío"


def test_plantillas_no_encienden_los_interruptores_apagados():
    text = EXAMPLE.read_text(encoding="utf-8")
    assert re.search(r"^WEB_PUSH_ENABLED=false$", text, re.MULTILINE)
    assert re.search(r"^THESIS_GO_ENABLED=false$", text, re.MULTILINE)
    assert re.search(r"^THESIS_NARRATIVE_LLM_ENABLED=0$", text, re.MULTILINE)
    assert re.search(r"^SECOND_ORDER_LLM_ENABLED=0$", text, re.MULTILINE)
    front = (ROOT / ".env.frontend.production.example").read_text(encoding="utf-8")
    assert re.search(r"^SIGNUP_AUTO_APPROVE=false$", front, re.MULTILINE)
    assert re.search(r"^ALLOW_AUTO_APPROVE=false$", front, re.MULTILINE)
