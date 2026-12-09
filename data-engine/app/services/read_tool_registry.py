"""Registro cerrado de lecturas. Preparación interna; todavía no conectado al chat.

El contexto y la autorización vienen del servidor, nunca del JSON del modelo.
No hay red, SQL, shell ni herramientas con efectos en este módulo.
"""

from __future__ import annotations

import json
import re
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.llm.contracts import ToolCall, ToolDefinition

_ALLOWED = frozenset({"company_facts", "company_thesis", "company_news", "company_documents"})
COMPOSITIONAL_ALLOWED = frozenset(
    {
        "simulate_sale_tax",
        "simulate_portfolio_whatif",
        "company_profile_bundle",
        "company_signals",
        "thesis_and_drift",
        "user_principles_and_lessons",
        "search_knowledge_rag",
        "macro_and_regime",
        "generate_work_product",
    }
)
_MAX_RESULT_BYTES = 32_768
_SOURCE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9:._/-]{0,255}")


class ReadToolError(ValueError):
    """Error estable sin contenido privado ni argumentos crudos."""


class ReadArguments(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    ticker: str = Field(min_length=1, max_length=24, pattern=r"^[A-Z0-9][A-Z0-9.^:-]*$")
    limit: int = Field(default=8, ge=1, le=100)


@dataclass(frozen=True, slots=True)
class ReadContext:
    principal_id: str
    tenant_id: str

    def __post_init__(self) -> None:
        if not all(isinstance(value, str) and value.strip() for value in (self.principal_id, self.tenant_id)):
            raise ValueError("Se requiere identidad y tenant del servidor")

    @property
    def user_id(self) -> str:
        return self.principal_id

    @classmethod
    def from_user(cls, *, tenant_id: str, user_id: str) -> ReadContext:
        return cls(principal_id=user_id, tenant_id=tenant_id)


@dataclass(frozen=True, slots=True)
class ReadResult:
    source_id: str
    as_of: datetime
    data: Mapping[str, Any]

    def __post_init__(self) -> None:
        if not isinstance(self.source_id, str) or _SOURCE_ID.fullmatch(self.source_id) is None:
            raise ReadToolError("Fuente inválida: ID ASCII de 1 a 256 caracteres")
        if not isinstance(self.as_of, datetime) or self.as_of.utcoffset() is None:
            raise ReadToolError("Resultado sin fecha con zona horaria")
        if not isinstance(self.data, Mapping):
            raise ReadToolError("Resultado no estructurado")
        try:
            envelope = {"source_id": self.source_id, "as_of": self.as_of.isoformat(), "data": dict(self.data)}
            encoded = json.dumps(envelope, allow_nan=False, ensure_ascii=False).encode("utf-8")
        except (ValueError, TypeError, RecursionError):
            raise ReadToolError("Resultado no serializable") from None
        if len(encoded) > _MAX_RESULT_BYTES:
            raise ReadToolError("Resultado excede el presupuesto")
        # Copia separada del objeto mutable que retiene el handler.
        object.__setattr__(self, "data", json.loads(encoded)["data"])


def _json_size(source_id: str, as_of: datetime, data: Mapping[str, Any]) -> int:
    envelope = {"source_id": source_id, "as_of": as_of.isoformat(), "data": dict(data)}
    return len(json.dumps(envelope, allow_nan=False, ensure_ascii=False).encode("utf-8"))


def _shrink_value(value: Any, max_str: int, max_items: int) -> Any:
    if isinstance(value, str):
        return value[:max_str] + ("…" if len(value) > max_str else "")
    if isinstance(value, list):
        return [_shrink_value(item, max_str, max_items) for item in value[:max_items]]
    if isinstance(value, dict):
        return {k: _shrink_value(v, max_str, max_items) for k, v in value.items()}
    return value


def bounded_read_result(
    *,
    source_id: str,
    as_of: datetime,
    data: Mapping[str, Any],
    max_bytes: int = _MAX_RESULT_BYTES,
) -> ReadResult:
    """Construye ``ReadResult`` ajustando listas y textos largos al tope de 32 KB."""
    payload = dict(data)
    if _json_size(source_id, as_of, payload) <= max_bytes:
        return ReadResult(source_id=source_id, as_of=as_of, data=payload)
    for max_str, max_items in ((800, 12), (400, 8), (200, 5), (120, 3), (60, 2)):
        shrunk = {k: _shrink_value(v, max_str, max_items) for k, v in payload.items()}
        shrunk["truncated"] = True
        if _json_size(source_id, as_of, shrunk) <= max_bytes:
            return ReadResult(source_id=source_id, as_of=as_of, data=shrunk)
    minimal = {
        "provenance": payload.get("provenance", "SIN_DATOS"),
        "status": payload.get("status", "ok"),
        "truncated": True,
        "summary": "Resultado recortado al presupuesto de 32 KB.",
    }
    return ReadResult(source_id=source_id, as_of=as_of, data=minimal)


ReadHandler = Callable[[ReadContext, Any], Awaitable[ReadResult]]
Authorizer = Callable[[ReadContext, str, Any], bool]


class ReadRegistry:
    """Solo handlers internos registrados por código de confianza.

    El authorizer debe comprobar acceso al tenant y al recurso en CADA llamada.
    Este contrato no sustituye las comprobaciones de permisos del servicio.
    """

    def __init__(
        self,
        *,
        handlers: Mapping[str, ReadHandler],
        authorize: Authorizer,
        allowed_names: frozenset[str] | None = None,
        argument_models: Mapping[str, type[BaseModel]] | None = None,
        descriptions: Mapping[str, str] | None = None,
    ) -> None:
        allowed = _ALLOWED if allowed_names is None else allowed_names
        if set(handlers) - allowed or any(not callable(handler) for handler in handlers.values()):
            raise ValueError("Herramienta no permitida")
        if not callable(authorize):
            raise ValueError("Se requiere autorización del servidor")
        models = dict(argument_models or {})
        for model in models.values():
            if not (isinstance(model, type) and issubclass(model, BaseModel)):
                raise ValueError("Esquema de argumentos inválido")
            if model.model_config.get("extra") != "forbid":
                raise ValueError("Los argumentos de lectura deben prohibir campos extra")
        self._handlers = dict(handlers)
        self._authorize = authorize
        self._argument_models = models
        self._descriptions = dict(descriptions or {})

    def definitions(self) -> tuple[ToolDefinition, ...]:
        return tuple(
            ToolDefinition(
                name=name,
                description=self._descriptions.get(
                    name,
                    "Lectura acotada de datos existentes con fuente y fecha. No ejecuta acciones.",
                ),
                parameters=self._argument_models.get(name, ReadArguments).model_json_schema(),
            )
            for name in sorted(self._handlers)
        )

    async def execute(self, context: ReadContext, call: ToolCall) -> ReadResult:
        handler = self._handlers.get(call.name)
        if handler is None:
            raise ReadToolError("Herramienta no disponible")
        schema = self._argument_models.get(call.name, ReadArguments)
        try:
            arguments = schema.model_validate(dict(call.arguments))
        except ValidationError:
            raise ReadToolError("Argumentos inválidos") from None
        if self._authorize(context, call.name, arguments) is not True:
            raise ReadToolError("Lectura no autorizada")
        result = await handler(context, arguments)
        if not isinstance(result, ReadResult):
            raise ReadToolError("Resultado sin contrato")
        # Revalidar también tras la ejecución: un handler no puede mutar datos
        # después de construir el objeto y saltarse el límite o el JSON estricto.
        return ReadResult(source_id=result.source_id, as_of=result.as_of, data=result.data)
