import { createInterface } from 'node:readline';
import { CliError, createClient, describeCliError } from './client.mjs';
import { COMMANDS, SilentExit } from './commands.mjs';
import { ConfigError, loadConfig } from './config.mjs';

export const VERSION = '0.2.0';

export const HELP = `gerarai ${VERSION} — CLI de GerarAI (https://gerarai.es)

Uso: gerarai <comando> [argumentos] [--json] [--base-url <url>] [--timeout <s>]

Cuenta y configuración
  login [--email <correo>]      Inicia sesión (contraseña por terminal oculta)
  logout                        Cierra sesión y borra la cookie guardada
  whoami                        Sesión activa o, con API key, clave y scopes
  key set [clave]|show|clear    API key de Ajustes → Conexiones → API pública
                                (sin clave la pide oculta; o GERARAI_API_KEY)
  config show                   Configuración efectiva (~/.config/gerarai)
  config set base-url <url>     Cambia la URL base (defecto https://gerarai.es)
  doctor                        Salud del servidor, backend y sesión

Datos (API key o sesión)
  search [texto] [--limit N] [--offset N]    Catálogo de empresas (con clave) o populares
  company <ticker>              Cotización extendida + resumen de valoración
  valuation <ticker...>         Resúmenes de valoración
  compare <ticker> <ticker...>  Valoración lado a lado
  thesis <ticker> [--out f.md]  Memo de tesis publicado (Markdown)
  moat [ticker] [--sector S] [--min-confidence N] [--limit N] [--csv]
  screener [--sector S] [--min-confidence N] [--min-score N] [--sort campo] [--limit N]
  screens [--limit N]           Tus screeners guardados (API key, screener:read)
  screen <id> [--limit N] [--offset N]       Resultados de un screener guardado
  news <ticker> [--days 1-30]   Novedades de la empresa
  watchlist [--limit N] [--offset N]         Tu watchlist
  portfolio                     Resumen de tu cartera
  propicks [--limit N] [--offset N]  Selección ProPicks vigente (API key, research:read)
  community [texto] [--limit N] [--offset N]  Feed de tesis de la comunidad (API key, community:read)
  community-thesis <id> [--content]  Detalle de una tesis de la comunidad
  alerts                        Alertas y canales de entrega

Opciones globales: --json (salida JSON), --help, --version
Entorno: GERARAI_BASE_URL, GERARAI_API_KEY, GERARAI_SESSION_COOKIE, GERARAI_CONFIG
Ejemplos:
  gerarai login --email tu@correo.es
  gerarai valuation NVDA MSFT --json
  gerarai compare NVDA MSFT GOOGL
  gerarai thesis NVDA --out tesis-nvda.md
  gerarai screener --sector Technology --limit 10
  gerarai screens && gerarai screen 1 --limit 20
  gerarai propicks --limit 10`

// Flags sin valor: nunca consumen el siguiente argumento. Sin esta lista,
// «gerarai --json doctor» se comía «doctor» como valor de --json e imprimía
// la ayuda con salida 0, y «valuation --json NVDA» perdía el ticker.
const BOOLEAN_FLAGS = new Set(['json', 'help', 'version', 'csv', 'content']);

// Flags conocidas (globales + de comando). Una desconocida es error de uso
// (salida 2), no se ignora: un agente que escribe --jsoon debe enterarse,
// no recibir la tabla humana creyendo que pidió JSON.
const KNOWN_FLAGS = new Set([
    ...BOOLEAN_FLAGS,
    'base-url', 'timeout', 'email', 'limit', 'offset', 'sector',
    'min-confidence', 'min-score', 'sort', 'days', 'out',
]);

/** Separa argumentos posicionales y flags --nombre [valor]. */
export function parseArgs(argv) {
    const args = [];
    const flags = {};
    for (let i = 0; i < argv.length; i += 1) {
        const token = argv[i];
        if (token.startsWith('--')) {
            const eq = token.indexOf('=');
            const name = eq === -1 ? token.slice(2) : token.slice(2, eq);
            const inline = eq === -1 ? undefined : token.slice(eq + 1);
            if (BOOLEAN_FLAGS.has(name)) {
                flags[name] = inline === undefined ? true : inline !== 'false';
            } else if (inline !== undefined) flags[name] = inline;
            else if (argv[i + 1] !== undefined && !argv[i + 1].startsWith('--')) flags[name] = argv[++i];
            else flags[name] = true;
        } else {
            args.push(token);
        }
    }
    return { args, flags };
}

async function prompt(question) {
    const rl = createInterface({ input: process.stdin, output: process.stderr });
    try {
        return (await new Promise((resolve) => rl.question(question, resolve))).trim();
    } finally {
        rl.close();
    }
}

/** Contraseña sin eco en terminal; en pipe lee una línea. */
async function promptSecret(question) {
    if (!process.stdin.isTTY) return prompt(question);
    process.stderr.write(question);
    return new Promise((resolve) => {
        const stdin = process.stdin;
        stdin.setRawMode(true);
        stdin.resume();
        stdin.setEncoding('utf8');
        let value = '';
        const onData = (chunk) => {
            for (const char of chunk) {
                if (char === '\r' || char === '\n') {
                    stdin.setRawMode(false);
                    stdin.pause();
                    stdin.removeListener('data', onData);
                    process.stderr.write('\n');
                    resolve(value);
                    return;
                }
                if (char === '\u0003') process.exit(130);
                if (char === '\u007f') value = value.slice(0, -1);
                else value += char;
            }
        };
        stdin.on('data', onData);
    });
}

export async function run(argv, { env = process.env, out = console.log, err = console.error, fetchImpl } = {}) {
    const { args, flags } = parseArgs(argv);
    const [command, ...rest] = args;
    if (flags.version || command === 'version') {
        out(VERSION);
        return 0;
    }
    if (!command || flags.help || command === 'help') {
        out(HELP);
        return 0;
    }
    const writeJsonError = (error) => {
        if (flags.json) out(JSON.stringify({ error: describeCliError(error) }));
    };
    const usageError = (message) => {
        err(`${message}\n\n${HELP}`);
        writeJsonError(new CliError(message, { code: 'usage_error' }));
        return 2;
    };
    if (!Object.hasOwn(COMMANDS, command)) return usageError(`Comando desconocido: ${command}`);
    const handler = COMMANDS[command];
    const unknownFlag = Object.keys(flags).find((name) => !KNOWN_FLAGS.has(name));
    if (unknownFlag) return usageError(`Opción desconocida: --${unknownFlag}`);
    const missingValue = Object.entries(flags).find(
        ([name, value]) => value === true && !BOOLEAN_FLAGS.has(name),
    );
    if (missingValue) return usageError(`La opción --${missingValue[0]} necesita un valor.`);
    if (flags.json && flags.csv) return usageError('No combines --json y --csv: elige un formato.');
    try {
        const [action, field, value] = rest;
        const repairingBase = command === 'config' && action === 'set' && field === 'base-url' && value;
        const config = loadConfig(env, repairingBase ? value : flags['base-url']);
        const timeoutMs = flags.timeout ? Number(flags.timeout) * 1000 : 30_000;
        if (!Number.isFinite(timeoutMs) || timeoutMs <= 0) throw new CliError('--timeout debe ser segundos > 0.');
        const ctx = {
            config,
            env,
            json: Boolean(flags.json),
            out,
            prompt,
            promptSecret,
            client: createClient(config, { timeoutMs, ...(fetchImpl ? { fetchImpl } : {}) }),
        };
        const status = await handler(ctx, rest, flags);
        return status ?? process.exitCode ?? 0;
    } catch (error) {
        if (error instanceof SilentExit) return 0;
        if (error instanceof CliError || error instanceof ConfigError) {
            err(`Error: ${error.message}`);
            if (error.hint) err(`  → ${error.hint}`);
            if (error instanceof ConfigError) {
                const hint = 'Corrige el origen con «gerarai config set base-url <url>» o usa «--base-url <url>» para una sola ejecución.';
                err(`  → ${hint}`);
                writeJsonError(new CliError(error.message, { code: 'invalid_config', hint }));
            } else {
                writeJsonError(error);
            }
            return 1;
        }
        err(flags.json ? 'Error inesperado.' : `Error inesperado: ${error?.message ?? error}`);
        writeJsonError(error);
        return 1;
    }
}
