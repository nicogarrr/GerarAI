/** Cliente HTTP de la API de GerarAI (superficie pública de gerarai.es).
 *
 *  Autenticación: API key de usuario (`gerarai key set`, creada en
 *  Ajustes → Conexiones → API pública) contra la API pública v1, o cookie
 *  de sesión de better-auth (`gerarai login`) para las rutas de la web.
 *  Con clave, los comandos de datos usan /api/v1/* y sus scopes.
 */

import { normalizeBaseUrl } from './config.mjs';

export class CliError extends Error {
    /** code: categoría estable para agentes (usage_error, api_key_required, …);
     *  exitCode: 2 = error de uso, 1 = error de ejecución. */
    constructor(message, { hint = null, status = null, code = 'error', exitCode = 1 } = {}) {
        super(message);
        this.name = 'CliError';
        this.hint = hint;
        this.status = status;
        this.code = code;
        this.exitCode = exitCode;
    }
}

/** Códigos estables para agentes, derivados en local, nunca copiados de una
 *  respuesta: unauthenticated/forbidden/not_found/rate_limited/server_error
 *  salen del status HTTP; el resto, del code explícito del CliError. */
export function describeCliError(error) {
    if (!(error instanceof CliError)) {
        return { code: 'internal_error', http_status: null, message: 'Error inesperado.', hint: null };
    }
    const status = error.status;
    const httpCode = {
        401: 'unauthenticated',
        403: 'forbidden',
        404: 'not_found',
        429: 'rate_limited',
    }[status] ?? (status >= 500 ? 'server_error' : status >= 300 && status < 400 ? 'redirect_refused' : status !== null ? 'http_error' : null);
    return {
        code: error.code !== 'error' ? error.code : httpCode ?? 'command_failed',
        http_status: status,
        message: error.message,
        hint: error.hint,
    };
}

function effectiveRequest(baseUrl, path) {
    const requestedPath = path.split('?', 1)[0];
    if (!/^\/api\/[a-z][a-z0-9-]*(?:\/|$)/.test(requestedPath) ||
        /[\\#\s]|%(?:2f|5c|25)/i.test(requestedPath) || path.includes('#')) {
        throw new CliError('Ruta de API no válida.', { code: 'invalid_route' });
    }
    const url = new URL(path, baseUrl);
    if (url.origin !== baseUrl || url.pathname !== requestedPath) throw new CliError('Ruta de API no válida.', { code: 'invalid_route' });
    return url;
}

function hideSecrets(value, config, password) {
    const cookie = config.sessionCookie;
    const secrets = [config.apiKey, cookie, password];
    if (cookie) {
        for (const pair of cookie.split(';')) {
            const equals = pair.indexOf('=');
            if (equals !== -1) secrets.push(pair.slice(equals + 1).trim());
        }
    }
    let safe = typeof value === 'string' ? value : '';
    const variants = new Set();
    for (const secret of secrets) {
        if (typeof secret !== 'string' || !secret) continue;
        variants.add(secret);
        try { variants.add(encodeURIComponent(secret)); } catch { /* remove raw value */ }
    }
    for (const secret of [...variants].sort((a, b) => b.length - a.length)) {
        safe = safe.replaceAll(secret, '[oculto]');
    }
    return safe.replace(/[\x00-\x1f\x7f-\x9f]/g, ' ').slice(0, 160);
}

export function createClient(config, { fetchImpl = fetch, timeoutMs = 30_000 } = {}) {
    const baseUrl = normalizeBaseUrl(config.baseUrl);
    async function request(path, { method = 'GET', body = null, accept = 'application/json' } = {}) {
        const url = effectiveRequest(baseUrl, path);
        const route = url.pathname;
        const headers = { Accept: accept, 'User-Agent': 'gerarai-cli/0.3.0' };
        if (isPublicApi(route)) {
            if (config.apiKey) headers.Authorization = `Bearer ${config.apiKey}`;
        } else if (config.sessionCookie) {
            headers.Cookie = config.sessionCookie;
        }
        const init = { method, headers, redirect: 'manual', signal: AbortSignal.timeout(timeoutMs) };
        if (body !== null) {
            headers['Content-Type'] = 'application/json';
            init.body = JSON.stringify(body);
        }
        let response;
        try {
            response = await fetchImpl(url.href, init);
        } catch (error) {
            if (error?.name === 'TimeoutError' || error?.name === 'AbortError') {
                throw new CliError(`La petición superó ${timeoutMs / 1000}s.`, {
                    code: 'timeout',
                    hint: 'Reintenta o sube el plazo con --timeout <segundos>.',
                });
            }
            throw new CliError('No se pudo conectar con GerarAI.', {
                code: 'connection_failed',
                hint: 'Comprueba tu conexión y la URL base (gerarai config show).',
            });
        }
        if (response.status >= 300 && response.status < 400) {
            throw new CliError(`Redirección HTTP ${response.status} no seguida.`, {
                status: response.status,
                hint: 'Configura la URL base final de confianza con «gerarai config set base-url <url>».',
            });
        }
        let text;
        try { text = await response.text(); } catch { throw new CliError('No se pudo leer la respuesta de GerarAI.', { code: 'response_unreadable' }); }
        if (!response.ok) {
            throw httpError(response.status, text, route, (detail) => hideSecrets(detail, config, body?.password));
        }
        return { status: response.status, headers: response.headers, text };
    }

    async function getJson(path) {
        const { text } = await request(path);
        let data;
        try {
            data = text ? JSON.parse(text) : null;
        } catch {
            throw new CliError('GerarAI devolvió una respuesta que no es JSON.', {
                code: 'invalid_response',
                hint: 'Puede que la URL base no apunte a GerarAI (gerarai doctor).',
            });
        }
        return unwrapSection(data, effectiveRequest(baseUrl, path).pathname, (detail) => hideSecrets(detail, config));
    }

    async function getText(path, accept = 'text/markdown') {
        const { text } = await request(path, { accept });
        return text;
    }

    return { request, getJson, getText, baseUrl };
}

/** Las secciones del inicio responden {data, error}; se devuelve data y un
 *  error de sección se convierte en CliError legible. */
export function unwrapSection(data, path = '', redact = (detail) => detail) {
    // API pública v1: {data, meta:{request_id}}.
    if (data && typeof data === 'object' && !Array.isArray(data) && 'data' in data && 'meta' in data) {
        return data.data;
    }
    if (data && typeof data === 'object' && !Array.isArray(data) && 'data' in data && 'error' in data) {
        if (data.error) {
            throw new CliError(`El servidor devolvió un error de sección en ${path}: ${redact(typeof data.error === 'string' ? data.error : data.error?.message) || 'sin detalle'}`, {
                code: 'section_error',
                hint: 'Reintenta en unos segundos; si persiste, «gerarai doctor».',
            });
        }
        return data.data;
    }
    return data;
}

function isPublicApi(path) {
    return path.startsWith('/api/v1/');
}

export function httpError(status, text, path, redact = (detail) => detail) {
    let detail = '';
    try {
        const parsed = JSON.parse(text);
        detail = parsed?.error?.message || parsed?.error || parsed?.detail || parsed?.message || '';
    } catch { /* ignore non-JSON response bodies */ }
    detail = typeof detail === 'string' ? redact(detail) : '';
    const suffix = detail ? `: ${detail}` : '';
    const safePath = redact(path);
    if (status === 401) {
        return new CliError(`No autenticado (401) en ${safePath}${suffix}`, {
            status,
            hint: isPublicApi(path)
                ? 'Revisa tu API key («gerarai key show») en Ajustes → Conexiones → API pública.'
                : 'Inicia sesión con «gerarai login» o revisa GERARAI_SESSION_COOKIE.',
        });
    }
    if (status === 403) {
        return new CliError(`Acceso denegado (403) en ${safePath}${suffix}`, {
            status,
            hint: 'Si usas API key, puede faltarle el scope de este bloque: crea una clave con ese permiso en Ajustes → Conexiones → API pública.',
        });
    }
    if (status === 404) {
        return new CliError(`No encontrado (404) en ${safePath}${suffix}`, {
            status,
            hint: 'Revisa el ticker; si es una tesis, puede que aún no haya ninguna publicada.',
        });
    }
    if (status === 429) {
        return new CliError(`Demasiadas peticiones (429) en ${safePath}${suffix}`, {
            status,
            hint: 'Espera un minuto y reintenta.',
        });
    }
    if (status >= 500) {
        return new CliError(`Error del servidor (${status}) en ${safePath}${suffix}`, {
            status,
            hint: 'Comprueba el estado con «gerarai doctor» y reintenta.',
        });
    }
    return new CliError(`Error HTTP ${status} en ${safePath}${suffix}`, { status });
}

/** Extrae las cookies de sesión de una respuesta de login (Set-Cookie). */
export function sessionCookieFromHeaders(headers) {
    const raw =
        typeof headers.getSetCookie === 'function'
            ? headers.getSetCookie()
            : [headers.get?.('set-cookie')].filter(Boolean);
    const pairs = raw.map((cookie) => cookie.split(';')[0].trim()).filter(Boolean);
    return pairs.length ? pairs.join('; ') : null;
}
