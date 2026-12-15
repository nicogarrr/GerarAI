"""Bounded HTTP fetching for user-supplied public URLs.

Redirects are followed manually and every hop is resolved and validated. The
validated IP is then pinned into the HTTP connection: Host remains the original
hostname for virtual hosting and TLS SNI, while the socket backend can connect
only to the already-approved address. Responses are streamed with a hard byte
limit so a remote server cannot force an unbounded allocation.
"""

from __future__ import annotations

import ipaddress
import socket
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC
from email.utils import parsedate_to_datetime
from http.cookies import SimpleCookie

try:
    # API privada de httpcore (no hay equivalente publico en httpx para
    # conectar a una IP fijada manteniendo Host/SNI). Si un upgrade la mueve,
    # falla cerrado y en voz alta en vez de romperse en silencio.
    from httpcore._backends.anyio import AnyIOBackend
    from httpcore._backends.base import AsyncNetworkStream
    from httpcore._backends.sync import SyncBackend
except ImportError as exc:  # pragma: no cover - defensa ante upgrades
    raise RuntimeError(
        "httpcore internal backend modules moved; public_fetch IP pinning "
        "requires the httpcore 1.x private backends. Pin httpcore or update "
        "the pinning code."
    ) from exc
from typing import Any
from urllib.parse import urljoin, urlparse, urlunparse

import anyio
import httpx

from app.llm.egress_guard import is_public_ip

MAX_REDIRECTS = 3
DEFAULT_MAX_BYTES = 15 * 1024 * 1024
DEFAULT_TIMEOUT_SECONDS = 30.0
USER_AGENT = "GerarAI Public Document Fetcher/1.0"


def _parse_content_length(value: object) -> int | None:
    """Content-Length con try/default: un header ausente o basura devuelve
    None (el límite duro del stream sigue protegiendo) en vez de romper."""
    if value is None:
        return None
    try:
        parsed = int(str(value).strip())
    except (TypeError, ValueError):
        return None
    return parsed if parsed >= 0 else None


@dataclass(frozen=True)
class _PublicTarget:
    url: str
    request_url: str
    address: str
    host_header: str
    sni_hostname: str | None


class _PinnedConnectionMixin:
    _target: _PublicTarget | None = None

    def _pinned_target(self, host: str, port: int) -> _PublicTarget:
        if self._target is None:
            raise RuntimeError("Public fetch transport is missing its validated target")
        parsed = urlparse(self._target.request_url)
        expected_port = parsed.port or (443 if parsed.scheme == "https" else 80)
        if port != expected_port:
            raise RuntimeError("Public fetch transport attempted an unexpected port")
        if host != self._target.address:
            raise RuntimeError("Public fetch transport attempted an unvalidated address")
        return self._target


class _SyncPinnedNetworkBackend(_PinnedConnectionMixin, SyncBackend):
    def __enter__(self):
        super().__enter__()
        return self

    def __exit__(self, exc_type, exc_value, traceback) -> None:
        super().__exit__(exc_type, exc_value, traceback)

    def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: Iterable[Any] | None = None,
    ):
        target = self._pinned_target(host, port)
        return super().connect_tcp(
            target.address,
            port,
            timeout=timeout,
            local_address=local_address,
            socket_options=socket_options,
        )


class _AsyncPinnedNetworkBackend(_PinnedConnectionMixin, AnyIOBackend):
    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: Iterable[Any] | None = None,
    ) -> AsyncNetworkStream:
        target = self._pinned_target(host, port)
        return await super().connect_tcp(
            target.address,
            port,
            timeout=timeout,
            local_address=local_address,
            socket_options=socket_options,
        )


def _parse_public_url(url: str) -> tuple[Any, str, int]:
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"}:
        raise ValueError("Only http(s) URLs can be fetched")
    if parsed.username or parsed.password:
        raise ValueError("URLs with embedded credentials are not allowed")
    hostname = parsed.hostname
    if not hostname:
        raise ValueError("URL must include a hostname")
    try:
        explicit_port = parsed.port
        default_port = 443 if parsed.scheme == "https" else 80
        port = default_port if explicit_port is None else explicit_port
    except ValueError as exc:
        raise ValueError("URL contains an invalid port") from exc
    if port != default_port:
        raise ValueError("Only the standard port for the URL scheme is allowed (http:80, https:443)")
    return parsed, hostname, port


def _validated_addresses(addresses: Iterable[Any]) -> tuple[str, ...]:
    unique: set[str] = set()
    for item in addresses:
        try:
            address = str(item[4][0]).split("%", 1)[0]
            parsed_ip = ipaddress.ip_address(address)
        except (IndexError, TypeError, ValueError) as exc:
            raise ValueError("URL resolved to an invalid address") from exc
        # is_global solo no basta: ``::127.0.0.1`` (IPv4-compatible, ::/96) y
        # ``64:ff9b::a9fe:a9fe`` (NAT64 -> 169.254.169.254) son "globales" para
        # ipaddress y apuntan a loopback/metadata. Mismo criterio que el egress
        # del LLM (IPv4 embebida en mapped/compatible/6to4/Teredo/NAT64).
        if not is_public_ip(parsed_ip):
            raise ValueError("Private, loopback, link-local, or reserved URLs are not allowed")
        unique.add(str(parsed_ip))
    if not unique:
        raise ValueError("URL hostname has no usable address")
    return tuple(sorted(unique, key=lambda value: (ipaddress.ip_address(value).version, value)))


def _build_target(
    parsed: Any,
    hostname: str,
    port: int,
    addresses: Iterable[Any],
) -> _PublicTarget:
    validated = _validated_addresses(addresses)
    request_netloc = validated[0]
    if ":" in request_netloc:
        request_netloc = f"[{request_netloc}]"
    if port != (443 if parsed.scheme == "https" else 80):
        request_netloc = f"{request_netloc}:{port}"
    request_url = urlunparse(parsed._replace(netloc=request_netloc))

    url_host = hostname
    if ":" in url_host:
        url_host = f"[{url_host}]"
    if port != (443 if parsed.scheme == "https" else 80):
        url_host = f"{url_host}:{port}"
    host_header = url_host
    sni_hostname = None
    try:
        literal = ipaddress.ip_address(hostname)
    except ValueError:
        sni_hostname = hostname
    else:
        if literal != ipaddress.ip_address(validated[0]):
            raise ValueError("URL hostname and resolved address do not match")

    return _PublicTarget(
        url=parsed.geturl(),
        request_url=request_url,
        address=validated[0],
        host_header=host_header,
        sni_hostname=sni_hostname,
    )


def _resolve_public_url(url: str) -> _PublicTarget:
    parsed, hostname, port = _parse_public_url(url)
    try:
        addresses = socket.getaddrinfo(
            hostname,
            port,
            type=socket.SOCK_STREAM,
        )
    except socket.gaierror as exc:
        raise ValueError("URL hostname could not be resolved") from exc
    return _build_target(parsed, hostname, port, addresses)


async def _resolve_public_url_async(url: str) -> _PublicTarget:
    parsed, hostname, port = _parse_public_url(url)
    try:
        addresses = await anyio.getaddrinfo(
            hostname,
            port,
            type=socket.SOCK_STREAM,
        )
    except socket.gaierror as exc:
        raise ValueError("URL hostname could not be resolved") from exc
    return _build_target(parsed, hostname, port, addresses)


def validate_public_url(url: str) -> str:
    return _resolve_public_url(url).url


def _connect_pinned_httpcore(*, client: httpx.Client, target: _PublicTarget) -> None:
    transport = client._transport  # type: ignore[attr-defined]
    if not isinstance(transport, httpx.HTTPTransport):
        raise RuntimeError("Public fetch client is not using the HTTP transport")
    backend = _SyncPinnedNetworkBackend()
    backend._target = target
    transport._pool._network_backend = backend  # type: ignore[attr-defined]


async def _connect_pinned_httpcore_async(
    *, client: httpx.AsyncClient, target: _PublicTarget
) -> None:
    transport = client._transport  # type: ignore[attr-defined]
    if not isinstance(transport, httpx.AsyncHTTPTransport):
        raise RuntimeError("Public fetch client is not using the async HTTP transport")
    backend = _AsyncPinnedNetworkBackend()
    backend._target = target
    transport._pool._network_backend = backend  # type: ignore[attr-defined]


def _read_limited(chunks: Iterable[bytes], max_bytes: int) -> bytes:
    content = bytearray()
    for chunk in chunks:
        content.extend(chunk)
        if len(content) > max_bytes:
            raise ValueError(f"Remote document exceeds {max_bytes // (1024 * 1024)}MB limit")
    return bytes(content)


def _redirect_target(response: httpx.Response, current_url: str) -> str | None:
    if response.status_code not in {301, 302, 303, 307, 308}:
        return None
    location = response.headers.get("location")
    if not location:
        raise ValueError("Remote server returned a redirect without a location")
    return urljoin(current_url, location)


def fetch_public_url(
    url: str,
    *,
    max_bytes: int = DEFAULT_MAX_BYTES,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
    allowed_url: Callable[[str], bool] | None = None,
    user_agent: str | None = None,
) -> tuple[bytes, str | None, str]:
    # ``user_agent``: fuentes que exigen un agente con contacto (Wikidata
    # limita a 1 petición/min el genérico); por defecto, el de siempre.
    if allowed_url is not None and not allowed_url(url):
        raise ValueError("Public fetch URL denied by source policy")
    target = _resolve_public_url(url)
    headers = {"User-Agent": user_agent or USER_AGENT, "Accept": "*/*"}
    with httpx.Client(
        timeout=timeout,
        follow_redirects=False,
        headers=headers,
        transport=httpx.HTTPTransport(trust_env=False),
    ) as client:
        for _ in range(MAX_REDIRECTS + 1):
            _connect_pinned_httpcore(client=client, target=target)
            with client.stream(
                "GET",
                target.request_url,
                headers={"Host": target.host_header},
                extensions={"sni_hostname": target.sni_hostname},
            ) as response:
                target_value = _redirect_target(response, target.url)
                if target_value is not None:
                    if allowed_url is not None and not allowed_url(target_value):
                        raise ValueError("Public fetch redirect denied by source policy")
                    target = _resolve_public_url(target_value)
                    continue
                response.raise_for_status()
                content_length = _parse_content_length(response.headers.get("content-length"))
                if content_length is not None and content_length > max_bytes:
                    raise ValueError(
                        f"Remote document exceeds {max_bytes // (1024 * 1024)}MB limit"
                    )
                content = _read_limited(response.iter_bytes(), max_bytes)
                return content, response.headers.get("content-type"), target.url
    raise ValueError(f"Too many redirects (maximum {MAX_REDIRECTS})")


async def fetch_public_url_async(
    url: str,
    *,
    max_bytes: int = DEFAULT_MAX_BYTES,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
    headers: dict[str, str] | None = None,
    allowed_url: Callable[[str], bool] | None = None,
) -> tuple[bytes, str | None, str]:
    if allowed_url is not None and not allowed_url(url):
        raise ValueError("Public fetch URL denied by source policy")
    target = await _resolve_public_url_async(url)
    request_headers = {"User-Agent": USER_AGENT, "Accept": "*/*"}
    if headers:
        request_headers.update(headers)
    headers = request_headers
    async with httpx.AsyncClient(
        timeout=timeout,
        follow_redirects=False,
        headers=headers,
        transport=httpx.AsyncHTTPTransport(trust_env=False),
    ) as client:
        for _ in range(MAX_REDIRECTS + 1):
            await _connect_pinned_httpcore_async(client=client, target=target)
            async with client.stream(
                "GET",
                target.request_url,
                headers={"Host": target.host_header},
                extensions={"sni_hostname": target.sni_hostname},
            ) as response:
                target_value = _redirect_target(response, target.url)
                if target_value is not None:
                    if allowed_url is not None and not allowed_url(target_value):
                        raise ValueError("Public fetch redirect denied by source policy")
                    target = await _resolve_public_url_async(target_value)
                    continue
                response.raise_for_status()
                content_length = _parse_content_length(response.headers.get("content-length"))
                if content_length is not None and content_length > max_bytes:
                    raise ValueError(
                        f"Remote document exceeds {max_bytes // (1024 * 1024)}MB limit"
                    )
                content = bytearray()
                async for chunk in response.aiter_bytes():
                    content.extend(chunk)
                    if len(content) > max_bytes:
                        raise ValueError(
                            f"Remote document exceeds {max_bytes // (1024 * 1024)}MB limit"
                        )
                return bytes(content), response.headers.get("content-type"), target.url
    raise ValueError(f"Too many redirects (maximum {MAX_REDIRECTS})")


_STRIP_RESPONSE_HEADERS = {"content-encoding", "content-length", "transfer-encoding", "set-cookie"}


_FORBIDDEN_SESSION_HEADERS = frozenset({"cookie", "authorization", "proxy-authorization", "host"})


@dataclass
class _StoredCookie:
    coded_value: str  # tal como lo emitio el servidor (con comillas si las llevaba)
    secure: bool
    path: str
    expires_at: float | None  # epoch; None = cookie de sesion (vive lo que la sesion)


def _default_cookie_path(request_path: str) -> str:
    """RFC 6265 5.1.4: directorio de la ruta de la peticion."""
    if not request_path.startswith("/") or request_path.count("/") == 1:
        return "/"
    return request_path[: request_path.rindex("/")]


def _path_matches(request_path: str, cookie_path: str) -> bool:
    """RFC 6265 5.1.4 path-match."""
    if request_path == cookie_path:
        return True
    if not request_path.startswith(cookie_path):
        return False
    return cookie_path.endswith("/") or request_path[len(cookie_path)] == "/"


class PublicSession:
    """Sesion HTTP acotada para portales publicos con POST y cookie de sesion
    (p. ej. ASP.NET WebForms con ``__VIEWSTATE``).

    Mismas garantias que ``fetch_public_url``: cada salto se valida contra
    ``allowed_url`` y contra la politica de IP publica, la IP validada se fija
    en la conexion (Host/SNI originales), las redirecciones se siguen a mano
    (maximo ``MAX_REDIRECTS``) y el cuerpo tiene tope duro de bytes.

    Cabeceras: ``extra_headers`` NO admite Cookie, Authorization,
    Proxy-Authorization ni Host (ValueError): un valor estatico viajaria a
    cualquier host de la allowlist en una redireccion y se saltaria la jar.
    Las cookies solo salen de la jar.

    Cookies (subconjunto declarado de RFC 6265): "host-only": una cookie se
    guarda para el host EXACTO que la emitio y solo se reenvia a ese host,
    nunca a otro (aunque este en la allowlist). Se respetan Secure (no sale
    por http), Path (o la ruta por defecto; path-match RFC 6265), Max-Age
    (tiene prioridad; <=0 borra) y Expires (pasado borra). El valor se guarda
    y reenvia tal como lo emitio el servidor (``coded_value``, con comillas),
    asi un ';' dentro de comillas no se reinterpreta como otra cookie. NO se
    implementa: Domain (se ignora), SameSite, HttpOnly (irrelevante sin
    navegador), limites de numero/tamano de cookies, listas de sufijos
    publicos. La sesion vive lo que viva el objeto: no se persiste nada.

    Devuelve ``httpx.Response`` ya leida (``.text``, ``.headers``,
    ``.status_code``, ``raise_for_status()``). No lanza por status >=400: el
    llamador decide (p. ej. leer Retry-After antes de ``raise_for_status``).
    Un POST redirigido con 301/302/303 pasa a GET sin cuerpo; con 307/308 se
    rechaza (reenviar un cuerpo a otro destino no se hace en silencio).
    """

    def __init__(
        self,
        *,
        allowed_url: Callable[[str], bool],
        user_agent: str | None = None,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        max_bytes: int = DEFAULT_MAX_BYTES,
        extra_headers: dict[str, str] | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._allowed_url = allowed_url
        self._timeout = timeout
        self._max_bytes = max_bytes
        self._clock = clock
        self._headers = {"User-Agent": user_agent or USER_AGENT, "Accept": "*/*"}
        for name, value in (extra_headers or {}).items():
            if name.lower() in _FORBIDDEN_SESSION_HEADERS:
                raise ValueError(f"PublicSession does not accept the {name!r} header")
            self._headers[name] = value
        self._cookies: dict[str, dict[tuple[str, str], _StoredCookie]] = {}

    def __enter__(self) -> PublicSession:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self._cookies.clear()

    def get(self, url: str) -> httpx.Response:
        return self._request("GET", url, None)

    def post(self, url: str, data: dict[str, str]) -> httpx.Response:
        return self._request("POST", url, data)

    def _cookie_header(self, host: str, https: bool, path: str = "/") -> str | None:
        now = self._clock()
        jar = self._cookies.get(host, {})
        sendable = []
        for (name, cookie_path), cookie in list(jar.items()):
            if cookie.expires_at is not None and cookie.expires_at <= now:
                del jar[(name, cookie_path)]
            elif (https or not cookie.secure) and _path_matches(path, cookie_path):
                sendable.append((name, cookie_path, cookie))
        # RFC 6265 5.4: rutas mas largas primero.
        sendable.sort(key=lambda item: -len(item[1]))
        pairs = [f"{name}={cookie.coded_value}" for name, _path, cookie in sendable]
        return "; ".join(pairs) if pairs else None

    def _store_cookies(self, host: str, response: httpx.Response, request_path: str = "/") -> None:
        now = self._clock()
        for raw in response.headers.get_list("set-cookie"):
            cookie: SimpleCookie = SimpleCookie()
            cookie.load(raw)  # el parser descarta en silencio lo ilegible
            for name, morsel in cookie.items():
                path = morsel["path"] or _default_cookie_path(request_path)
                jar = self._cookies.setdefault(host, {})
                expires_at = self._expiry(morsel, now)
                if expires_at is not None and expires_at <= now:
                    jar.pop((name, path), None)
                else:
                    jar[(name, path)] = _StoredCookie(
                        morsel.coded_value, bool(morsel["secure"]), path, expires_at
                    )

    @staticmethod
    def _expiry(morsel: Any, now: float) -> float | None:
        max_age = _int_or_none(morsel["max-age"])
        if max_age is not None:  # Max-Age manda sobre Expires
            return now + max_age
        raw_expires = morsel["expires"]
        if raw_expires:
            try:
                parsed = parsedate_to_datetime(raw_expires)
                if parsed.tzinfo is None:
                    parsed = parsed.replace(tzinfo=UTC)
                return parsed.timestamp()
            except (TypeError, ValueError):
                return None
        return None

    def _request(self, method: str, url: str, data: dict[str, str] | None) -> httpx.Response:
        for _ in range(MAX_REDIRECTS + 1):
            if not self._allowed_url(url):
                raise ValueError("Public session URL denied by source policy")
            target = _resolve_public_url(url)
            host = (urlparse(target.url).hostname or "").lower()
            headers = {**self._headers, "Host": target.host_header}
            request_path = urlparse(target.url).path or "/"
            cookie = self._cookie_header(host, target.url.lower().startswith("https:"), request_path)
            if cookie:
                headers["Cookie"] = cookie
            with httpx.Client(
                timeout=self._timeout,
                follow_redirects=False,
                transport=httpx.HTTPTransport(trust_env=False),
            ) as client:
                _connect_pinned_httpcore(client=client, target=target)
                with client.stream(
                    method,
                    target.request_url,
                    headers=headers,
                    data=data,
                    extensions={"sni_hostname": target.sni_hostname},
                ) as response:
                    self._store_cookies(host, response, request_path)
                    next_url = _redirect_target(response, target.url)
                    if next_url is not None:
                        if method == "POST":
                            if response.status_code not in {301, 302, 303}:
                                raise ValueError(
                                    "Public session refuses to resend a POST body on a 307/308 redirect"
                                )
                            method, data = "GET", None
                        url = next_url
                        continue
                    content_length = _parse_content_length(response.headers.get("content-length"))
                    if content_length is not None and content_length > self._max_bytes:
                        raise ValueError(
                            f"Remote document exceeds {self._max_bytes // (1024 * 1024)}MB limit"
                        )
                    content = _read_limited(response.iter_bytes(), self._max_bytes)
                    kept = [
                        (k, v)
                        for k, v in response.headers.multi_items()
                        if k.lower() not in _STRIP_RESPONSE_HEADERS
                    ]
                    return httpx.Response(
                        response.status_code,
                        headers=kept,
                        content=content,
                        request=httpx.Request(method, target.url),
                    )
        raise ValueError(f"Too many redirects (maximum {MAX_REDIRECTS})")


def _int_or_none(value: object) -> int | None:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None
