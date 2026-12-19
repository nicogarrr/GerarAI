"""Coteja dos recibos saneados ya guardados; no obtiene inventarios.

Uso: python scripts/ops/verify_release_inventory.py ESPERADO.json OBSERVADO.json
Formato v1: {"schema_version":1, "services":{SERVICIO: ARTEFACTO},
"rollback":{"frontend-oracle":ARTEFACTO,"backend":ARTEFACTO}}.
ARTEFACTO: {"kind":"image_id"|"manifest_digest", "digest":"sha256:<64 hex>",
"revision":"<40 hex del commit>"}. Observado admite omitir entradas o usar
null para no acreditadas. No mezclar un ID local con un digest de registro.

El esperado debe proceder del recibo aprobado de build, no reconstruirse
copiando el observado. La igualdad no autentica la fuente de los recibos,
no prueba QA, disponibilidad, backup ni recuperación. El mínimo v1 es la
topología app del compose; incluir en ambos cualquier servicio activo extra.
Salida JSON sin rutas, valores de entrada, secretos ni configuración. Salidas:
0 coincidencia, 1 no acreditado, 2 entrada inválida/lectura fallida.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

MAX_BYTES = 64 * 1024
MAX_SERVICES = 48
REQUIRED_SERVICES = frozenset({
    "frontend-oracle", "backend", "scheduler", "worker", "worker-official-closes",
    "worker-prices", "worker-externa", "worker-sec", "worker-finnhub", "worker-yahoo",
    "worker-dca-manual", "worker-thesis", "worker-kpis", "worker-alerts", "worker-gdelt",
    "worker-knowledge", "worker-documents",
})
ROLLBACK_SERVICES = frozenset({"frontend-oracle", "backend"})
SERVICE = re.compile(r"[a-z][a-z0-9-]{0,47}", re.ASCII)
DIGEST = re.compile(r"sha256:[0-9a-f]{64}", re.ASCII)
REVISION = re.compile(r"[0-9a-f]{40}", re.ASCII)
KINDS = ("image_id", "manifest_digest")


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate key")
        result[key] = value
    return result


def read_receipt(path: Path) -> object:
    if not path.is_file():
        raise OSError("not a regular file")
    with path.open("rb") as file:
        raw = file.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("receipt too large")
    return json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_object)


def _artifact_valid(value: object, *, optional: bool) -> bool:
    if value is None:
        return optional
    if not isinstance(value, dict) or set(value) != {"kind", "digest", "revision"}:
        return False
    kind, digest, revision = value["kind"], value["digest"], value["revision"]
    return (
        kind in KINDS
        and isinstance(digest, str) and DIGEST.fullmatch(digest) is not None
        and isinstance(revision, str) and REVISION.fullmatch(revision) is not None
    )


def _receipt_valid(value: object, *, observed: bool) -> bool:
    if not isinstance(value, dict) or set(value) != {"schema_version", "services", "rollback"}:
        return False
    if type(value["schema_version"]) is not int or value["schema_version"] != 1:
        return False
    services, rollback = value["services"], value["rollback"]
    if not isinstance(services, dict) or not isinstance(rollback, dict):
        return False
    if len(services) > MAX_SERVICES or not ROLLBACK_SERVICES.issuperset(rollback):
        return False
    if not observed and (not REQUIRED_SERVICES.issubset(services) or set(rollback) != ROLLBACK_SERVICES):
        return False
    return (
        all(isinstance(name, str) and SERVICE.fullmatch(name) is not None for name in services)
        and all(_artifact_valid(x, optional=observed) for x in services.values())
        and all(_artifact_valid(x, optional=observed) for x in rollback.values())
    )


def compare(expected: object, observed: object) -> tuple[int, dict]:
    checks = (("expected", expected, False), ("observed", observed, True))
    for side, value, is_observed in checks:
        if not _receipt_valid(value, observed=is_observed):
            return 2, {"status": "not_verified", "issues": [{"code": f"invalid_{side}_receipt"}]}

    assert isinstance(expected, dict) and isinstance(observed, dict)
    issues: list[dict] = []
    for section, safe_names in (("services", REQUIRED_SERVICES), ("rollback", ROLLBACK_SERVICES)):
        expected_items, observed_items = expected[section], observed[section]
        extras = len(set(observed_items) - set(expected_items))
        if extras:
            issues.append({"section": section, "code": "unexpected_entries", "count": extras})
        for name in sorted(expected_items):
            before, after = expected_items[name], observed_items.get(name)
            if after is None:
                code = "missing_artifact"
            elif before["kind"] != after["kind"]:
                code = "different_digest_kind"
            elif before["digest"] != after["digest"]:
                code = "different_digest"
            elif before["revision"] != after["revision"]:
                code = "different_revision"
            else:
                continue
            # No mostrar nombres arbitrarios de los recibos, ni siquiera si
            # pasan el formato. Los servicios del compose son nombres fijos.
            issues.append({"section": section, "service": name if name in safe_names else "additional",
                           "code": code})
    return int(bool(issues)), {"status": "not_verified" if issues else "identity_verified", "issues": issues}


def main(args: list[str]) -> int:
    if len(args) != 2:
        result = {"status": "not_verified", "issues": [{"code": "expected_two_receipt_files"}]}
        return _emit(2, result)
    inputs = []
    for side, arg in zip(("expected", "observed"), args, strict=True):
        try:
            inputs.append(read_receipt(Path(arg)))
        except (OSError, ValueError, RecursionError):
            return _emit(2, {"status": "not_verified", "issues": [{"code": f"unreadable_{side}_receipt"}]})
    code, result = compare(*inputs)
    return _emit(code, result)


def _emit(code: int, result: dict) -> int:
    print(json.dumps(result, separators=(",", ":")))
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
