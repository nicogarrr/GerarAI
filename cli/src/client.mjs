/** Cliente HTTP de la API de GerarAI (superficie pública de gerarai.es).
 *
 *  Autenticación: API key de usuario (`gerarai key set`, creada en
 *  Ajustes → Conexiones → API pública) contra la API pública v1, o cookie
 *  de sesión de better-auth (`gerarai login`) para las rutas de la web.
 *  Con clave, los comandos de datos usan /api/v1/* y sus scopes.
 */

export class CliError extends Error {
    constructor(message, { hint = null, status = null } = {}) {
        super(message);
        this.name = 'CliError';
        this.hint = hint;
        this.status = status;
    }
}

export function createClient(config, { fetchImpl = fetch, timeoutMs = 30_000 } = {}) {
    async function request(path, { method = 'GET', body = null, accept = 'application/json' } = {}) {
        const headers = { Accept: accept, 'User-Agent': 'gerarai-cli/0.2.0' };
        if (config.sessionCookie) headers.Cookie = config.sessionCookie;
        if (config.apiKey) {
            headers.Authorization = `Bearer ${config.apiKey}`;
            headers['X-API-Key'] = config.apiKey;
        }
        let init = { method, headers, signal: AbortSignal.timeout(timeoutMs) };
        if (body !== null) {
            headers['Content-Type'] = 'application/json';
            init = { ...init, body: JSON.stringify(body) };
        }
        let response;
        try {
            response = await fetchImpl(`${config.baseUrl}${path}`, init);
        } catch (error) {
            if (error?.name === 'TimeoutError' || error?.name === 'AbortError') {
                throw new CliError(`La petición a ${config.baseUrl}${path} superó ${timeoutMs / 1000}s.`, {
                    hint: 'Reintenta o sube el plazo con --timeout <segundos>.',
                });
            }
            throw new CliError(`No se pudo conectar con ${config.baseUrl} (${error?.message ?? error}).`, {
                hint: 'Comprueba tu conexión y la URL base (gerarai config show).',
            });
        }
        const text = await response.text();
        if (!response.ok) throw httpError(response.status, text, path);
        return { status: response.status, headers: response.headers, text };
    }

    async function getJson(path) {
        const { text } = await request(path);
        let data;
        try {
            data = text ? JSON.parse(text) : null;
        } catch {
            throw new CliError(`Respuesta no-JSON de ${path}: ${text.slice(0, 120)}`, {
                hint: 'Puede que la URL base no apunte a GerarAI (gerarai doctor).',
            });
        }
        return unwrapSection(data, path);
    }

    async function getText(path, accept = 'text/markdown') {
        const { text } = await request(path, { accept });
        return text;
    }

    return { request, getJson, getText, baseUrl: config.baseUrl };
}

/** Las secciones del inicio responden {data, error}; se devuelve data y un
 *  error de sección se convierte en CliError legible. */
export function unwrapSection(data, path = '') {
    // API pública v1: {data, meta:{request_id}}.
    if (data && typeof data === 'object' && !Array.isArray(data) && 'data' in data && 'meta' in data) {
        return data.data;
    }
    if (data && typeof data === 'object' && !Array.isArray(data) && 'data' in data && 'error' in data) {
        if (data.error) {
            throw new CliError(`El servidor devolvió un error de sección en ${path}: ${data.error}`, {
                hint: 'Reintenta en unos segundos; si persiste, «gerarai doctor».',
            });
        }
        return data.data;
    }
    return data;
}

export function httpError(status, text, path) {
    let detail = '';
    try {
        const parsed = JSON.parse(text);
        detail = parsed?.error?.message || parsed?.error || parsed?.detail || parsed?.message || '';
    } catch {
        detail = text.slice(0, 160);
    }
    const suffix = detail ? `: ${detail}` : '';
    if (status === 401) {
        return new CliError(`No autenticado (401) en ${path}${suffix}`, {
            status,
            hint: 'Revisa tu API key («gerarai key show», se crea en Ajustes → Conexiones → API pública) o inicia sesión con «gerarai login».',
        });
    }
    if (status === 403) {
        return new CliError(`Acceso denegado (403) en ${path}${suffix}`, {
            status,
            hint: 'Si usas API key, puede faltarle el scope de este bloque: crea una clave con ese permiso en Ajustes → Conexiones → API pública.',
        });
    }
    if (status === 404) {
        return new CliError(`No encontrado (404) en ${path}${suffix}`, {
            status,
            hint: 'Revisa el ticker; si es una tesis, puede que aún no haya ninguna publicada.',
        });
    }
    if (status === 429) {
        return new CliError(`Demasiadas peticiones (429) en ${path}${suffix}`, {
            status,
            hint: 'Espera un minuto y reintenta.',
        });
    }
    if (status >= 500) {
        return new CliError(`Error del servidor (${status}) en ${path}${suffix}`, {
            status,
            hint: 'Comprueba el estado con «gerarai doctor» y reintenta.',
        });
    }
    return new CliError(`Error HTTP ${status} en ${path}${suffix}`, { status });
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
