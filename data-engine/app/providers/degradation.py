"""Degradado explícito por proveedor: vocabulario compartido.

Auditoría 3 (2026-12-11), hueco P1 nº 7: una respuesta vacía era
indistinguible de un proveedor caído. El síntoma concreto: el RAG
legacy devolvía ``[]`` ante cualquier fallo (fail-open) y la búsqueda
universal lo publicaba como ``vector_status="available"`` con cero
filas. La frontera unificada y el contexto de tesis ya se suscribieron
al camino fail-closed (``raise_on_error=True``, #7727); este módulo es
el vocabulario común para que el resto de consumidores marque igual.

Contrato:

- ``ProviderOutcome`` acompaña SIEMPRE a un dato servido que pueda
  venir de un proveedor caído: ``status`` + ``served_from`` +
  ``as_of`` (fecha del dato servido, nunca la de la consulta).
- Servir el último dato bueno está permitido SOLO con su fecha visible
  (``describe()`` la incluye); servirlo sin fecha es inventar frescura.
- ``outcome_for_search`` distingue los tres casos que antes se
  confundían en ``[]``: sin evidencia (vacío legítimo), proveedor
  caído (vacío con error) y éxito.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from typing import Literal


class ProviderStatus(StrEnum):
    """Estado de un proveedor en el momento de servir el dato."""

    OK = "ok"
    DEGRADED = "degraded"  # responde parcial o con reintentos (p. ej. 429)
    DOWN = "down"  # no responde: sin dato nuevo
    STALE = "stale"  # responde, pero el dato supera su techo de frescura
    UNKNOWN = "unknown"  # nunca sondeado: no se afirma salud


ServedFrom = Literal["live", "last_good", "none"]


@dataclass(frozen=True)
class ProviderOutcome:
    """Marca de degradado que acompaña a un dato servido.

    ``as_of`` es la fecha DEL DATO servido (``None`` solo si no hay
    dato que servir). ``served_from="last_good"`` exige ``as_of`` con
    fecha: un último dato bueno sin fecha es indistinguible de un dato
    fresco.
    """

    provider_key: str
    status: ProviderStatus
    served_from: ServedFrom
    as_of: datetime | None = None
    detail: str = ""

    def __post_init__(self) -> None:
        if self.served_from == "last_good" and self.as_of is None:
            raise ValueError("last_good exige as_of: un dato bueno sin fecha no se sirve")

    @property
    def is_down(self) -> bool:
        return self.status is ProviderStatus.DOWN

    def describe(self) -> str:
        """Línea visible al usuario (ES): qué se sirve y de cuándo es.

        El texto depende del ESTADO, no solo de ``served_from``: un
        proveedor desconocido o desactualizado no se presenta como
        caído ni como dato en vivo. ``detail`` es diagnóstico interno
        (p. ej. la excepción) y nunca se interpola en la línea visible.
        """
        date = self.as_of.date().isoformat() if self.as_of is not None else None
        if self.status is ProviderStatus.DOWN:
            if self.served_from == "last_good" and date is not None:
                return f"último dato bueno de {date} (proveedor caído)"
            return "sin dato (proveedor caído)"
        if self.status is ProviderStatus.DEGRADED:
            if self.served_from == "last_good" and date is not None:
                return f"último dato bueno de {date} (proveedor degradado)"
            if self.served_from == "live":
                return f"dato en vivo de {date} (proveedor degradado)" if date else "dato en vivo (proveedor degradado)"
            return "sin dato (proveedor degradado)"
        if self.status is ProviderStatus.STALE:
            if self.served_from == "last_good" and date is not None:
                return f"último dato bueno de {date} (desactualizado)"
            if self.served_from == "live" and date is not None:
                return f"dato de {date} (desactualizado)"
            return "sin dato reciente"
        if self.status is ProviderStatus.UNKNOWN:
            if self.served_from == "last_good" and date is not None:
                return f"último dato bueno de {date} (estado del proveedor desconocido)"
            if self.served_from == "live" and date is not None:
                return f"dato de {date} (estado del proveedor desconocido)"
            return "sin dato (estado del proveedor desconocido)"
        # OK
        if self.served_from == "live":
            if date is not None:
                return f"dato en vivo de {date}"
            if self.detail == "sin evidencia":
                return "sin evidencia"
            return "en vivo"
        if self.served_from == "last_good" and date is not None:
            return f"último dato bueno de {date}"
        return "sin dato"


def outcome_for_search(
    provider_key: str,
    *,
    rows: list | None,
    error: tuple[str, str] | None,
) -> ProviderOutcome:
    """Marca de degradado para una búsqueda que devuelve lista.

    - ``error`` presente → DOWN: el ``[]`` es una caída, no «sin
      evidencia». Es el caso que antes se tragaba el fail-open.
    - ``rows`` no vacías → OK en vivo.
    - ``rows`` vacías sin error → OK vacío legítimo («sin evidencia»),
      distinguible del anterior por ``status``.
    """
    if error is not None:
        exc_type, message = error
        return ProviderOutcome(
            provider_key=provider_key,
            status=ProviderStatus.DOWN,
            served_from="none",
            detail=f"{exc_type}: {message}",
        )
    if rows:
        return ProviderOutcome(
            provider_key=provider_key,
            status=ProviderStatus.OK,
            served_from="live",
        )
    return ProviderOutcome(
        provider_key=provider_key,
        status=ProviderStatus.OK,
        served_from="live",
        detail="sin evidencia",
    )


def stale_label(as_of: datetime | None, *, now: datetime | None = None) -> str:
    """Etiqueta de antigüedad: «dato de 2026-12-10 (hace 1 día)».

    ``None`` → «sin fecha»: nunca se presenta un dato sin fecha como
    fresco. La edad se calcula en días enteros.
    """
    if as_of is None:
        return "sin fecha"
    ref = now or datetime.now(UTC)
    when = as_of.date().isoformat()
    if as_of.date() > ref.date():
        return f"dato de {when} (fecha futura)"
    days = (ref.date() - as_of.date()).days
    if days == 0:
        return f"dato de {when} (hoy)"
    if days == 1:
        return f"dato de {when} (hace 1 día)"
    return f"dato de {when} (hace {days} días)"
