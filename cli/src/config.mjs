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

export function loadConfig(env = process.env) {
    const path = configPath(env);
    let file = {};
    if (existsSync(path)) {
        try {
            file = JSON.parse(readFileSync(path, 'utf8'));
        } catch {
            throw new Error(
                `Configuración corrupta en ${path}: no es JSON válido. Bórrala o corrígela y vuelve a ejecutar «gerarai login».`,
            );
        }
    }
    return {
        path,
        baseUrl: trimSlash(env.GERARAI_BASE_URL || file.baseUrl || DEFAULT_BASE_URL),
        apiKey: env.GERARAI_API_KEY || file.apiKey || null,
        sessionCookie: env.GERARAI_SESSION_COOKIE || file.sessionCookie || null,
        email: file.email || null,
        file,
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
            file = {};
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

export function trimSlash(url) {
    return String(url).replace(/\/+$/, '');
}

/** Enmascara un secreto para mostrarlo: «abcd…wxyz» (nunca entero). */
export function maskSecret(value) {
    if (!value) return '(sin definir)';
    const text = String(value);
    if (text.length <= 8) return '••••';
    return `${text.slice(0, 4)}…${text.slice(-4)}`;
}
