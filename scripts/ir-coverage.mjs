/**
 * Informe SOLO LECTURA de cobertura del registro IR (lib/ir-registry.ts) frente a una lista de tickers.
 *
 * Recibe los tickers como ENTRADA (argumento o fichero); no consulta produccion ni red ni abre URLs.
 * Dice cuales no tienen entrada en el registro (ausencia != "no disponible": el registro es manual y
 * parcial) y cuanto hace que se verifico cada entrada (`verifiedOn`). Sin tickers no hay porcentaje: N/D.
 *
 * Uso: npm run report:ir-coverage -- --tickers META,NVDA,IBE [--file ruta] [--today AAAA-MM-DD] [--stale-days 30]
 *   --file: tickers separados por saltos de linea o comas; las lineas que empiezan por # se ignoran.
 */
import { readFileSync } from 'node:fs';
import { basename } from 'node:path';

// @ts-expect-error TS5097: node --experimental-strip-types exige la extension explicita.
import { IR_REGISTRY } from '../lib/ir-registry.ts';

const TICKER = /^[A-Z0-9][A-Z0-9.\-]{0,11}$/;
const DAY_MS = 86_400_000;

/** Fecha ISO real AAAA-MM-DD (round-trip por UTC) o null. */
function isoDay(value) {
    if (typeof value !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return null;
    const [y, m, d] = value.split('-').map(Number);
    const dt = new Date(Date.UTC(y, m - 1, d));
    return dt.getUTCFullYear() === y && dt.getUTCMonth() === m - 1 && dt.getUTCDate() === d ? value : null;
}

/** Dias enteros entre dos fechas ISO validas (to - from). */
function daysBetween(from, to) {
    return Math.round((Date.parse(to) - Date.parse(from)) / DAY_MS);
}

/** Separa por comas/saltos de linea, quita comentarios (#) y vacios. */
export function parseTickers(text) {
    return String(text)
        .split('\n')
        .filter((line) => !line.trim().startsWith('#'))
        .join(',')
        .split(',')
        .map((s) => s.trim())
        .filter((s) => s !== '');
}

export function irCoverage(registry, rawTickers, today, staleDays = 30) {
    const day = isoDay(today);
    if (!day) throw new Error('today debe ser AAAA-MM-DD');
    if (!Number.isInteger(staleDays) || staleDays < 0) throw new Error('stale-days debe ser un entero >= 0');
    const seen = new Set();
    const cubiertos = [];
    const sinRegistro = [];
    const posibleAliasBme = [];
    const invalidos = [];
    for (const raw of rawTickers) {
        const ticker = String(raw).trim().toUpperCase();
        if (!TICKER.test(ticker)) {
            invalidos.push(String(raw));
            continue;
        }
        if (seen.has(ticker)) continue;
        seen.add(ticker);
        if (Object.prototype.hasOwnProperty.call(registry, ticker)) cubiertos.push(ticker);
        else if (!ticker.includes('.') && Object.prototype.hasOwnProperty.call(registry, `${ticker}.MC`)) posibleAliasBme.push(ticker);
        else sinRegistro.push(ticker);
    }
    cubiertos.sort();
    sinRegistro.sort();
    posibleAliasBme.sort();
    const antiguedad = cubiertos
        .map((ticker) => {
            const verified = isoDay(registry[ticker].verifiedOn);
            const dias = verified ? daysBetween(verified, day) : null;
            // Sin fecha legible o con fecha futura no se afirma frescura: N/D.
            return { ticker, verifiedOn: verified, dias: dias !== null && dias >= 0 ? dias : null, vieja: dias !== null && dias >= 0 ? dias > staleDays : null };
        })
        .sort((a, b) => (b.dias ?? -1) - (a.dias ?? -1) || a.ticker.localeCompare(b.ticker));
    const solicitados = seen.size;
    return {
        today: day,
        stale_days: staleDays,
        solicitados,
        cubiertos: cubiertos.length,
        sin_registro: sinRegistro,
        posible_alias_bme: posibleAliasBme,
        invalidos,
        cobertura_pct: solicitados === 0 ? 'N/D' : Math.round((cubiertos.length / solicitados) * 1000) / 10,
        verificacion_vieja: antiguedad.filter((a) => a.vieja === true).length,
        verificacion_sin_dato: antiguedad.filter((a) => a.vieja === null).length,
        antiguedad,
        nota: 'Ausencia en el registro no significa que la empresa no publique material IR; el alias BME (X -> X.MC) solo vale con bolsa BME, por eso no cuenta como cubierto.',
    };
}

export function parseArgs(argv) {
    const out = { tickers: [], file: null, today: null, staleDays: 30 };
    for (let i = 0; i < argv.length; i += 1) {
        const arg = argv[i];
        const next = argv[i + 1];
        if (arg === '--tickers' && next !== undefined) { out.tickers.push(...parseTickers(next)); i += 1; }
        else if (arg === '--file' && next !== undefined) { out.file = next; i += 1; }
        else if (arg === '--today' && next !== undefined) { out.today = next; i += 1; }
        else if (arg === '--stale-days' && next !== undefined) { out.staleDays = Number(next); i += 1; }
        else throw new Error(`argumento no reconocido o sin valor: ${arg}`);
    }
    return out;
}

const isMain = Boolean(process.argv[1]) && import.meta.url.endsWith(basename(process.argv[1]));
if (isMain) {
    const args = parseArgs(process.argv.slice(2));
    if (args.file) args.tickers.push(...parseTickers(readFileSync(args.file, 'utf8')));
    const today = args.today ?? new Date().toISOString().slice(0, 10);
    console.log(JSON.stringify(irCoverage(IR_REGISTRY, args.tickers, today, args.staleDays), null, 2));
}
