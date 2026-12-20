import { createInterface } from 'node:readline';
import { CliError, createClient, describeCliError } from './client.mjs';
import { COMMANDS, SilentExit } from './commands.mjs';
import { ConfigError, loadConfig } from './config.mjs';

export const VERSION = '0.3.0';

/** Contrato de salida (también en `gerarai --json --help`): un agente debe
 *  poder decidir sin parsear prosa si reintenta, corrige los argumentos o
 *  da el resultado por bueno. */
export const EXIT_CODES = {
    0: 'éxito (con --json, stdout es JSON; --csv y thesis sin --out son texto)',
    1: 'error de ejecución: red, HTTP, autenticación, configuración o resultado parcial',
    2: 'error de uso: comando, opción o argumento inválido, ausente o de más; corrige y reintenta',
};

export const COMMAND_HELP = {
    login: { usage: 'gerarai login [--email <correo>]', description: 'Inicia sesión (contraseña por terminal oculta)', flags: ['email'], maxArgs: 1 },
    logout: { usage: 'gerarai logout', description: 'Cierra sesión y borra la cookie guardada', flags: [], maxArgs: 0 },
    whoami: { usage: 'gerarai whoami', description: 'Sesión activa o, con API key, clave y scopes', flags: [], maxArgs: 0 },
    key: { usage: 'gerarai key set [clave]|show|clear', description: 'API key de Ajustes → Conexiones → API pública (sin clave la pide oculta; o GERARAI_API_KEY)', flags: [], maxArgs: 2 },
    config: { usage: 'gerarai config show|set base-url <url>', description: 'Configuración efectiva (~/.config/gerarai) o cambia la URL base', flags: [], maxArgs: 3 },
    doctor: { usage: 'gerarai doctor', description: 'Salud del servidor, backend y sesión', flags: [], maxArgs: 0 },
    search: { usage: 'gerarai search [texto] [--limit N] [--offset N]', description: 'Catálogo de empresas (con clave) o populares', flags: ['limit', 'offset'], maxArgs: Infinity },
    company: { usage: 'gerarai company <ticker>', description: 'Cotización extendida + resumen de valoración', flags: [], maxArgs: 1 },
    valuation: { usage: 'gerarai valuation <ticker...>', description: 'Resúmenes de valoración (máx. 20 tickers)', flags: [], maxArgs: Infinity },
    compare: { usage: 'gerarai compare <ticker> <ticker...>', description: 'Valoración lado a lado (máx. 20 tickers)', flags: [], maxArgs: Infinity },
    thesis: { usage: 'gerarai thesis <ticker> [--out f.md]', description: 'Memo de tesis publicado (Markdown)', flags: ['out'], maxArgs: 1 },
    moat: { usage: 'gerarai moat [ticker] [--sector S] [--min-confidence N] [--limit N] [--csv]', description: 'Ranking de fosos (moat)', flags: ['sector', 'min-confidence', 'limit', 'csv'], maxArgs: 1 },
    screener: { usage: 'gerarai screener [--sector S] [--min-confidence N] [--min-score N] [--sort campo] [--limit N] [--csv]', description: 'Screener sobre el ranking de fosos', flags: ['sector', 'min-confidence', 'min-score', 'sort', 'limit', 'csv'], maxArgs: 0 },
    screens: { usage: 'gerarai screens [--limit N]', description: 'Tus screeners guardados (API key, screener:read)', flags: ['limit'], maxArgs: 0 },
    screen: { usage: 'gerarai screen <id> [--limit N] [--offset N]', description: 'Resultados de un screener guardado', flags: ['limit', 'offset'], maxArgs: 1 },
    news: { usage: 'gerarai news <ticker> [--days 1-30]', description: 'Novedades de la empresa', flags: ['days'], maxArgs: 1 },
    watchlist: { usage: 'gerarai watchlist [--limit N] [--offset N]', description: 'Tu watchlist', flags: ['limit', 'offset'], maxArgs: 0 },
    portfolio: { usage: 'gerarai portfolio', description: 'Resumen de tu cartera', flags: [], maxArgs: 0 },
    propicks: { usage: 'gerarai propicks [--limit N] [--offset N]', description: 'Selección ProPicks vigente (API key, research:read)', flags: ['limit', 'offset'], maxArgs: 0 },
    community: { usage: 'gerarai community [texto] [--limit N] [--offset N]', description: 'Feed de tesis de la comunidad (API key, community:read)', flags: ['limit', 'offset'], maxArgs: Infinity },
    'community-thesis': { usage: 'gerarai community-thesis <id> [--content]', description: 'Detalle de una tesis de la comunidad', flags: ['content'], maxArgs: 1 },
    alerts: { usage: 'gerarai alerts', description: 'Alertas y canales de entrega', flags: [], maxArgs: 0 },
};

const GLOBAL_FLAGS = ['json', 'base-url', 'timeout', 'help', 'version'];

export const HELP = `gerarai ${VERSION} — CLI de GerarAI (https://gerarai.es)

Uso: gerarai <comando> [argumentos] [--json] [--base-url <url>] [--timeout <s>]
     gerarai help <comando>   Ayuda de un comando (también: gerarai <comando> --help)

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

Opciones globales: --json (salida JSON), --base-url <url>, --timeout <s>, --help/-h, --version/-v
Entorno: GERARAI_BASE_URL, GERARAI_API_KEY, GERARAI_SESSION_COOKIE, GERARAI_CONFIG
Salida: stdout = resultado (con --json, también el error como objeto JSON
  {"error":{"code":"…","http_status":N,"message":"…","hint":"…"}});
  stderr = texto humano y preguntas
Códigos de salida: 0 éxito · 1 error de ejecución o resultado parcial · 2 error de uso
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

/** Separa argumentos posicionales y flags --nombre [valor].
 *  «--» marca el fin de las opciones; -h/-v equivalen a --help/--version.
 *  Una booleana con valor distinto de true/false conserva el texto para que
 *  run() lo rechace como error de uso en vez de tomarlo por verdadero. */
export function parseArgs(argv) {
    const args = [];
    const flags = {};
    let optionsEnded = false;
    for (let i = 0; i < argv.length; i += 1) {
        const token = argv[i];
        if (optionsEnded) {
            args.push(token);
        } else if (token === '--') {
            optionsEnded = true;
        } else if (token === '-h' || token === '-v') {
            flags[token === '-h' ? 'help' : 'version'] = true;
        } else if (token.startsWith('--')) {
            const eq = token.indexOf('=');
            const name = eq === -1 ? token.slice(2) : token.slice(2, eq);
            const inline = eq === -1 ? undefined : token.slice(eq + 1);
            if (BOOLEAN_FLAGS.has(name)) {
                flags[name] = inline === undefined || inline === 'true'
                    ? true
                    : inline === 'false' ? false : inline;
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
        // EOF (stdin cerrado, típico en un agente) resuelve vacío en vez de
        // dejar la promesa colgada para siempre: quien llama decide el error.
        return (await new Promise((resolve) => {
            rl.once('close', () => resolve(''));
            rl.question(question, resolve);
        })).trim();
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
                if (char === '\u0003' || char === '\u0004') process.exit(130);
                if (char === '\u007f') value = value.slice(0, -1);
                else value += char;
            }
        };
        stdin.on('data', onData);
    });
}

function helpData(topic = null) {
    if (topic) {
        const spec = COMMAND_HELP[topic];
        return {
            name: 'gerarai', version: VERSION, command: topic,
            usage: spec.usage, description: spec.description,
            options: [...spec.flags.map((f) => `--${f}`), ...GLOBAL_FLAGS.map((f) => `--${f}`)],
            exit_codes: EXIT_CODES,
        };
    }
    return {
        name: 'gerarai', version: VERSION,
        usage: 'gerarai <comando> [argumentos] [--json] [--base-url <url>] [--timeout <s>]',
        commands: Object.entries(COMMAND_HELP).map(([name, spec]) => ({
            name, usage: spec.usage, description: spec.description,
            options: spec.flags.map((f) => `--${f}`),
        })),
        global_options: GLOBAL_FLAGS.map((f) => `--${f}`),
        exit_codes: EXIT_CODES,
        json_errors: 'con --json, un error es {"error":{"code":"…","http_status":N,"message":"…","hint":"…"}} en stdout y el texto humano en stderr',
    };
}

function commandHelpText(topic) {
    const spec = COMMAND_HELP[topic];
    return `${spec.usage}\n\n${spec.description}\n\nOpciones del comando: ${spec.flags.length ? spec.flags.map((f) => `--${f}`).join(', ') : '(ninguna)'}\nOpciones globales: --json, --base-url <url>, --timeout <s>, --help/-h, --version/-v\nCódigos de salida: 0 éxito · 1 error de ejecución o resultado parcial · 2 error de uso`;
}

/** Error en ambos canales: texto humano en stderr siempre y, con --json,
 *  el objeto {error:{code,http_status,message,hint}} en stdout, para que un
 *  agente que solo captura stdout reciba algo parseable también al fallar. */
function printError(out, err, flags, error) {
    const details = describeCliError(error);
    err(`Error: ${details.message}`);
    if (details.hint) err(`  → ${details.hint}`);
    if (flags.json) out(JSON.stringify({ error: details }));
}

function usageError(out, err, flags, message, topic = null) {
    err(`${message}\n\n${topic ? commandHelpText(topic) : HELP}`);
    if (flags.json) {
        out(JSON.stringify({ error: describeCliError(new CliError(message, { code: 'usage_error' })) }));
    }
    return 2;
}

export async function run(argv, { env = process.env, out = console.log, err = console.error, fetchImpl } = {}) {
    const { args, flags } = parseArgs(argv);
    const [command, ...rest] = args;

    // Primero la forma, después la intención: «--version --jsoon» o
    // «valuation --help --limit» son errores de uso, no éxitos silenciosos.
    const unknownFlag = Object.keys(flags).find((name) => !KNOWN_FLAGS.has(name));
    if (unknownFlag) return usageError(out, err, flags, `Opción desconocida: --${unknownFlag}`);
    const badBoolean = Object.entries(flags).find(
        ([name, value]) => BOOLEAN_FLAGS.has(name) && typeof value !== 'boolean',
    );
    if (badBoolean) {
        return usageError(out, err, flags, `La opción --${badBoolean[0]} es booleana: usa --${badBoolean[0]} o --${badBoolean[0]}=true|false.`);
    }
    const missingValue = Object.entries(flags).find(
        ([name, value]) => !BOOLEAN_FLAGS.has(name) && (value === true || value === ''),
    );
    if (missingValue) return usageError(out, err, flags, `La opción --${missingValue[0]} necesita un valor.`);

    if (flags.version || command === 'version') {
        if (args.length > 1 || (command && command !== 'version')) {
            return usageError(out, err, flags, '«--version» no admite un comando ni argumentos.');
        }
        out(flags.json ? JSON.stringify({ name: 'gerarai', version: VERSION }) : VERSION);
        return 0;
    }
    if (!command || flags.help || command === 'help') {
        const topic = command === 'help' ? rest[0] : command;
        const extra = command === 'help' ? rest.length > 1 : false;
        if (extra) return usageError(out, err, flags, '«gerarai help» admite un solo comando.');
        if (topic && !Object.hasOwn(COMMAND_HELP, topic)) {
            return usageError(out, err, flags, `Comando desconocido: ${topic}`);
        }
        if (flags.json) out(JSON.stringify(helpData(topic ?? null), null, 2));
        else out(topic ? commandHelpText(topic) : HELP);
        return 0;
    }
    if (!Object.hasOwn(COMMANDS, command)) return usageError(out, err, flags, `Comando desconocido: ${command}`);
    const handler = COMMANDS[command];

    // Una opción válida en otro comando pero no en este (--csv en portfolio,
    // --out en news) se ignoraba en silencio y el agente daba por hecho el
    // efecto. Igual con argumentos posicionales de más (company NVDA MSFT).
    const spec = COMMAND_HELP[command];
    const allowed = new Set([...GLOBAL_FLAGS, ...spec.flags]);
    const misplaced = Object.keys(flags).find((name) => !allowed.has(name));
    if (misplaced) {
        return usageError(out, err, flags, `La opción --${misplaced} no aplica a «gerarai ${command}».`, command);
    }
    if (rest.length > spec.maxArgs) {
        return usageError(out, err, flags, `«gerarai ${command}» no admite tantos argumentos: ${spec.usage}`, command);
    }

    try {
        const [action, field, value] = rest;
        const repairingBase = command === 'config' && action === 'set' && field === 'base-url' && value;
        const config = loadConfig(env, repairingBase ? value : flags['base-url']);
        const timeoutMs = flags.timeout ? Number(flags.timeout) * 1000 : 30_000;
        if (!Number.isFinite(timeoutMs) || timeoutMs <= 0) {
            throw new CliError('--timeout debe ser segundos > 0.', { code: 'usage_error', exitCode: 2 });
        }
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
        // Sin heredar process.exitCode: una invocación anterior en el mismo
        // proceso (tests, un agente que embebe run()) no debe teñir esta.
        return status ?? 0;
    } catch (error) {
        if (error instanceof SilentExit) return 0;
        if (error instanceof ConfigError) {
            const hint = 'Corrige el origen con «gerarai config set base-url <url>» o usa «--base-url <url>» para una sola ejecución.';
            printError(out, err, flags, new CliError(error.message, { code: 'invalid_config', hint }));
            return 1;
        }
        if (error instanceof CliError) {
            printError(out, err, flags, error);
            return error.exitCode ?? 1;
        }
        err(flags.json ? 'Error inesperado.' : `Error inesperado: ${error?.message ?? error}`);
        if (flags.json) out(JSON.stringify({ error: describeCliError(error) }));
        return 1;
    }
}
