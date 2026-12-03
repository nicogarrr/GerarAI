"""Diagnostico de memoria del proceso API: solo lectura, apagado por defecto.

Salida SOLO con ruta relativa:linea, tamanos en bytes y conteos. Nunca valores,
ni contenido de objetos, ni tenant. Con la flag apagada no se arranca
tracemalloc y la ruta responde 404.

Coste (declarado): tracemalloc con 1 frame suma overhead de CPU en cada
asignacion y memoria proporcional al numero de bloques vivos. Activarlo es una
decision de despliegue. take_snapshot copia la tabla de trazas: si el
contenedor tiene poco margen se omite y solo se devuelven contadores baratos.
"""

from __future__ import annotations

import re
import threading
import tracemalloc
from pathlib import Path
from typing import Any

MIN_HEADROOM_BYTES = 256 * 1024 * 1024
MAX_TOP = 50
_SITE = re.compile(r"^.*?(site-packages/)")
_lock = threading.Lock()


def start() -> bool:
    """Arranca tracemalloc (1 frame). Idempotente."""
    if tracemalloc.is_tracing():
        return False
    tracemalloc.start(1)
    return True


def _clean_path(filename: str) -> str:
    name = _SITE.sub("", filename.replace("\\", "/"))
    parts = [p for p in name.split("/") if p]
    return "/".join(parts[-4:])


def _read_int(path: str) -> int | None:
    try:
        raw = Path(path).read_text().strip()
        return int(raw) if raw.isdigit() else None
    except OSError:
        return None


def cgroup_headroom_bytes() -> int | None:
    limit = _read_int("/sys/fs/cgroup/memory.max")
    current = _read_int("/sys/fs/cgroup/memory.current")
    if limit is None or current is None:
        return None
    return max(limit - current, 0)


def proc_status_kb() -> dict[str, int]:
    out: dict[str, int] = {}
    try:
        for line in Path("/proc/self/status").read_text().splitlines():
            key, _, rest = line.partition(":")
            if key in {"VmRSS", "VmHWM", "VmSwap", "RssAnon", "Threads"}:
                digits = rest.split()[0] if rest.split() else ""
                if digits.isdigit():
                    out[key] = int(digits)
    except OSError:
        return out
    return out


def report(top: int = 20) -> dict[str, Any]:
    top = max(1, min(int(top), MAX_TOP))
    result: dict[str, Any] = {
        "process_kb": proc_status_kb(),
        "cgroup_headroom_bytes": cgroup_headroom_bytes(),
        "tracemalloc_enabled": tracemalloc.is_tracing(),
    }
    if not tracemalloc.is_tracing():
        return result
    current, peak = tracemalloc.get_traced_memory()
    result["traced_current_bytes"] = current
    result["traced_peak_bytes"] = peak
    result["tracemalloc_overhead_bytes"] = tracemalloc.get_tracemalloc_memory()
    headroom = result["cgroup_headroom_bytes"]
    if headroom is not None and headroom < MIN_HEADROOM_BYTES:
        result["snapshot_skipped"] = "low_headroom"
        return result
    with _lock:
        snap = tracemalloc.take_snapshot()
    snap = snap.filter_traces(
        (tracemalloc.Filter(False, tracemalloc.__file__),
         tracemalloc.Filter(False, "<frozen importlib._bootstrap>"))
    )
    result["top_lines"] = [
        {
            "file": _clean_path(s.traceback[0].filename),
            "line": s.traceback[0].lineno,
            "size_bytes": s.size,
            "count": s.count,
        }
        for s in snap.statistics("lineno")[:top]
    ]
    result["top_files"] = [
        {
            "file": _clean_path(s.traceback[0].filename),
            "size_bytes": s.size,
            "count": s.count,
        }
        for s in snap.statistics("filename")[:top]
    ]
    del snap
    return result


def token_ok(expected: str | None, given: str | None) -> bool:
    import hmac

    if not expected or not given:
        return False
    return hmac.compare_digest(expected.encode(), given.encode())


__all__ = ["MAX_TOP", "report", "start", "token_ok"]
