import { chmodSync, existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { homedir } from 'node:os';
import { dirname, join } from 'node:path';

export const DEFAULT_BASE_URL = 'https://gerarai.es';

/** Ruta del fichero de configuración: $XDG_CONFIG_HOME/gerarai/config.json
 *  o ~/.config/gerarai/config.json. GERARAI_CONFIG la sobrescribe (tests/CI). */
export function configPath(env = process.env) {
    if (env.GERARAI_CONFIG) return env.GERARAI_CONFIG;
    const base = env.XDG_CONFIG_HOME || join(homedir(), '.config');
    return join(base, 'gerarai', 'config.json');
}

export function loadConfig(env = process.env, explicitBase) {
    const path = configPath(env);
    let file = {};
    if (existsSync(path)) {
        try {
            file = JSON.parse(readFileSync(path, 'utf8'));
        } catch {
            throw new ConfigError(
                `Configuración corrupta en ${path}: no es JSON válido. Bórrala o corrígela y vuelve a ejecutar «gerarai login».`,
            );
        }
    }
    const baseUrl = normalizeBaseUrl(explicitBase ?? (env.GERARAI_BASE_URL || file.baseUrl || DEFAULT_BASE_URL));
    // Las credenciales antiguas no tenían origen propio: no inferirlo de baseUrl.
    const apiKeyOrigin = recordedOrigin(file.apiKeyOrigin);
    const sessionOrigin = recordedOrigin(file.sessionOrigin);
    return {
        path,
        baseUrl,
        apiKey: env.GERARAI_API_KEY || (apiKeyOrigin === baseUrl ? file.apiKey : null) || null,
        sessionCookie: env.GERARAI_SESSION_COOKIE || (sessionOrigin === baseUrl ? file.sessionCookie : null) || null,
        email: sessionOrigin === baseUrl ? file.email || null : null,
        needsApiKeyEntry: Boolean(file.apiKey && !apiKeyOrigin && !env.GERARAI_API_KEY),
        needsSessionEntry: Boolean(file.sessionCookie && !sessionOrigin && !env.GERARAI_SESSION_COOKIE),
    };
}

/** Guarda campos en el fichero de configuración con permisos 0600 (contiene
 *  la cookie de sesión y/o la API key: nunca debe ser legible por otros). */
export function saveConfig(patch, env = process.env) {
    const path = configPath(env);
    let file = {};
    if (existsSync(path)) {
        try {
            file = JSON.parse(readFileSync(path, 'utf8'));
        } catch {
            // Antes se sobrescribía en silencio y se perdían el resto de
            // campos guardados; mejor fallar y que se corrija el fichero.
            throw new ConfigError(
                `Configuración corrupta en ${path}: no es JSON válido. Bórrala o corrígela antes de guardar.`,
            );
        }
    }
    for (const [key, value] of Object.entries(patch)) {
        if (value === null || value === undefined) delete file[key];
        else file[key] = value;
    }
    mkdirSync(dirname(path), { recursive: true });
    writeFileSync(path, `${JSON.stringify(file, null, 2)}\n`, { mode: 0o600 });
    chmodSync(path, 0o600);
    return path;
}

export class ConfigError extends Error {}

export function normalizeBaseUrl(value) {
    let url;
    const text = typeof value === 'string' ? value.trim() : '';
    try { url = new URL(text); } catch { /* normalized error below */ }
    const local = ['localhost', '127.0.0.1', '[::1]'].includes(url?.hostname);
    if (!/^https?:\/\/[^/?#\\\s]+\/?$/i.test(text) || !url || url.username || url.password ||
        (url.protocol !== 'https:' && !(local && url.protocol === 'http:'))) {
        throw new ConfigError('La URL base debe ser un origen HTTPS sin ruta, parámetros ni credenciales. HTTP solo para localhost.');
    }
    return url.origin;
}

function recordedOrigin(value) {
    try { return normalizeBaseUrl(value); } catch { return null; }
}

/** Enmascara un secreto para mostrarlo: «abcd…wxyz» (nunca entero). */
export function maskSecret(value) {
    if (!value) return '(sin definir)';
    const text = String(value);
    if (text.length <= 8) return '••••';
    return `${text.slice(0, 4)}…${text.slice(-4)}`;
}
