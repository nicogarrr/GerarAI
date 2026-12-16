import { createTranslator } from '@/lib/i18n/translate';
/**
 * Adaptadores P13: traducen datos que la app ya tiene (cartera,
 * transacciones, series, TTM, biblioteca, diario del backend, tesis) a la
 * entrada de los motores puros de `cartera.ts` / `empresa.ts` / `tesis.ts`.
 *
 * Regla de la casa: nunca inventar. Un campo ausente queda ausente
 * (`undefined`) y el motor devuelve `sin_datos`; ningún adaptador rellena
 * con ceros ni medias disfrazadas de dato. Los cocientes derivados del TTM
 * (margen, conversión, deuda/EBITDA aprox., ROCE aprox.) se calculan solo
 * con numerador y denominador reales y del mismo TTM.
 */
import type {
    EscenarioGemelo,
    MovimientoMes,
    PosicionGemelo,
    PuntoSerie,
} from './cartera';
import type { DocumentoBiblioteca, FundamentalesEmpresa } from './empresa';
import {
    sellarRegistro,
    type EntradaDiario,
    type EntradaExpectativas,
    type RegistroVerificable,
    type TesisParaCritica,
} from './tesis';

const finito = (v: unknown): v is number => typeof v === 'number' && Number.isFinite(v);

/** Posiciones del gemelo desde los holdings valorados en divisa base. */
export function posicionesDesdeHoldings(
    holdings: { symbol: string; value: number | null }[],
    objetivos: Record<string, number> = {},
): PosicionGemelo[] {
    return holdings
        .filter((h) => finito(h.value) && h.value > 0 && h.symbol.trim() !== '')
        .map((h) => {
            const ticker = h.symbol.trim().toUpperCase();
            const objetivo = objetivos[ticker];
            return {
                ticker,
                valor: h.value as number,
                ...(finito(objetivo) && objetivo >= 0 && objetivo <= 1
                    ? { pesoObjetivo: objetivo }
                    : {}),
            };
        });
}

/** Escenarios estándar del gemelo: caída general y golpe a la mayor posición. */
export function escenariosGemelo(posiciones: PosicionGemelo[], locale: 'es' | 'en' = 'es'): EscenarioGemelo[] {
    const t = createTranslator(locale);
    const escenarios: EscenarioGemelo[] = [
        { nombre: t('portfolio.laboratorio.escenarios.shock10'), choqueGeneral: -0.1 },
        { nombre: t('portfolio.laboratorio.escenarios.shock20'), choqueGeneral: -0.2 },
    ];
    const mayor = [...posiciones].sort((a, b) => b.valor - a.valor)[0];
    if (mayor) {
        escenarios.push({
            nombre: t('portfolio.laboratorio.escenarios.single', { ticker: mayor.ticker }),
            choquesPorTicker: { [mayor.ticker]: -0.3 },
        });
    }
    return escenarios;
}

/**
 * Movimientos del informe mensual desde las operaciones reales. Comprar o
 * vender no es aportar dinero nuevo: solo cuentan como operaciones (y para
 * el ticker más activo); aportaciones/dividendos no se deducen de aquí.
 */
export function movimientosDesdeTransacciones(
    transacciones: { symbol: string; type: 'buy' | 'sell'; quantity: number; price: number; date: string }[],
): MovimientoMes[] {
    return transacciones
        .filter((t) => /^\d{4}-\d{2}-\d{2}/.test(t.date) && finito(t.quantity) && finito(t.price))
        .map((t) => ({
            fecha: t.date.slice(0, 10),
            tipo: t.type === 'buy' ? 'compra' as const : 'venta' as const,
            ticker: t.symbol.trim().toUpperCase(),
            importe: Math.abs(t.quantity * t.price),
        }));
}

/** Serie de cierres diarios desde las barras del gráfico de la ficha. */
export function serieDesdeBarras(
    barras: { date: string; close: number }[],
): PuntoSerie[] {
    const porFecha = new Map<string, number>();
    for (const b of barras) {
        if (/^\d{4}-\d{2}-\d{2}/.test(b.date) && finito(b.close) && b.close > 0) {
            porFecha.set(b.date.slice(0, 10), b.close);
        }
    }
    return [...porFecha.entries()]
        .sort(([a], [b]) => a.localeCompare(b))
        .map(([fecha, precio]) => ({ fecha, precio }));
}

export interface MetricaTtm {
    metric: string;
    value: string | number | null;
}

function valorTtm(metricas: MetricaTtm[], nombre: string): number | undefined {
    const m = metricas.find((x) => x.metric === nombre);
    if (!m || m.value === null) return undefined;
    const n = typeof m.value === 'number' ? m.value : Number(m.value);
    return Number.isFinite(n) ? n : undefined;
}

function cociente(numerador: number | undefined, denominador: number | undefined): number | undefined {
    if (numerador === undefined || denominador === undefined || denominador === 0) return undefined;
    const r = numerador / denominador;
    return Number.isFinite(r) ? r : undefined;
}

/**
 * Fundamentales del radar desde el TTM canónico de la ficha
 * (`/api/companies/{ticker}/ttm`). Deuda/EBITDA y ROCE son aproximaciones
 * declaradas: EBITDA ≈ resultado operativo + depreciación; capital
 * empleado ≈ patrimonio + deuda neta.
 */
export function fundamentalesDesdeTtm(ticker: string, metricas: MetricaTtm[]): FundamentalesEmpresa {
    const ingresos = valorTtm(metricas, 'revenue');
    const operativo = valorTtm(metricas, 'operating_income');
    const beneficio = valorTtm(metricas, 'net_income');
    const fcf = valorTtm(metricas, 'free_cash_flow');
    const deudaNeta = valorTtm(metricas, 'net_debt');
    const depreciacion = valorTtm(metricas, 'depreciation_amortization');
    const patrimonio = valorTtm(metricas, 'total_equity');
    const ebitda = operativo !== undefined && depreciacion !== undefined
        ? operativo + depreciacion
        : undefined;
    const capitalEmpleado = patrimonio !== undefined && deudaNeta !== undefined
        ? patrimonio + deudaNeta
        : undefined;
    const out: FundamentalesEmpresa = { ticker: ticker.toUpperCase() };
    const margen = cociente(operativo, ingresos !== undefined && ingresos > 0 ? ingresos : undefined);
    if (margen !== undefined) out.margenOperativo = margen;
    const roce = cociente(operativo, capitalEmpleado !== undefined && capitalEmpleado > 0 ? capitalEmpleado : undefined);
    if (roce !== undefined) out.roce = roce;
    const deuda = cociente(deudaNeta, ebitda !== undefined && ebitda > 0 ? ebitda : undefined);
    if (deuda !== undefined) out.deudaNetaEbitda = deuda;
    const conversion = cociente(fcf, beneficio !== undefined && beneficio > 0 ? beneficio : undefined);
    if (conversion !== undefined) out.conversionFcf = conversion;
    return out;
}

/**
 * Entrada del detector de expectativas: valor de mercado = precio ×
 * acciones en circulación del TTM; FCF actual = FCF TTM. Sin precio,
 * acciones o FCF positivo no hay entrada (null), nunca una estimación.
 */
export function entradaExpectativasDesdeTtm(
    precio: number | null,
    metricas: MetricaTtm[],
    tasaDescuento: number,
): EntradaExpectativas | null {
    const acciones = valorTtm(metricas, 'shares_outstanding');
    const fcf = valorTtm(metricas, 'free_cash_flow');
    if (!finito(precio) || precio <= 0 || acciones === undefined || acciones <= 0
        || fcf === undefined || fcf <= 0 || !finito(tasaDescuento)) {
        return null;
    }
    return { valorMercado: precio * acciones, fcfActual: fcf, tasaDescuento };
}

/** Documentos de la biblioteca para buscar/duplicados (metadatos reales). */
export function documentosDesdeBiblioteca(
    documentos: {
        id: number;
        title: string;
        author: string | null;
        collection_name?: string | null;
        ticker: string | null;
        publication_date: string | null;
        document_type: string;
    }[],
): DocumentoBiblioteca[] {
    return documentos.map((d) => ({
        id: String(d.id),
        titulo: d.title,
        // Texto buscable = metadatos que existen; el cuerpo vive en el RAG
        // de la Biblioteca, que ya tiene su buscador semántico.
        texto: [d.author, d.collection_name, d.document_type, d.ticker]
            .filter((x): x is string => Boolean(x))
            .join(' '),
        ...(d.ticker ? { ticker: d.ticker.toUpperCase() } : {}),
        ...(d.publication_date ? { fecha: d.publication_date.slice(0, 10) } : {}),
    }));
}

export interface EntradaJournalBackend {
    id: number;
    decision_date: string;
    decision: string;
    price: number | null;
    outcome?: {
        verdict: 'confirmed' | 'refuted' | 'mixed' | 'inconclusive';
        return_since_decision_pct: number | null;
    } | null;
}

function accionDesdeTexto(decision: string): EntradaDiario['accion'] | null {
    const d = decision.toLowerCase();
    if (/(compr|buy|add|a[ñn]ad)/.test(d)) return 'comprar';
    if (/(vend|sell|trim|reduc)/.test(d)) return 'vender';
    if (/(descart|reject|pass|evit)/.test(d)) return 'descartar';
    if (/(mant|hold|esper|watch|vigil)/.test(d)) return 'mantener';
    return null;
}

/**
 * Diario desde el decision-journal del backend (por ticker). La confianza
 * no la guarda el backend: se declara 0,5 neutra solo para el resumen y la
 * calibración se lee como «sin confianza declarada» en la UI; el acierto
 * sale del veredicto registrado (confirmed/refuted; mixed no puntúa).
 */
export function diarioDesdeJournal(
    ticker: string,
    entradas: EntradaJournalBackend[],
): EntradaDiario[] {
    const out: EntradaDiario[] = [];
    for (const e of entradas) {
        const accion = accionDesdeTexto(e.decision);
        if (!accion || !/^\d{4}-\d{2}-\d{2}/.test(e.decision_date)) continue;
        const acierto = e.outcome?.verdict === 'confirmed'
            ? true
            : e.outcome?.verdict === 'refuted'
                ? false
                : undefined;
        const pct = e.outcome?.return_since_decision_pct;
        out.push({
            id: `journal-${e.id}`,
            ticker: ticker.toUpperCase(),
            fecha: e.decision_date.slice(0, 10),
            accion,
            confianza: 0.5,
            ...(finito(e.price) && e.price > 0 ? { precio: e.price } : {}),
            ...(acierto !== undefined ? { acierto } : {}),
            ...(finito(pct) ? { rentabilidad: pct / 100 } : {}),
        });
    }
    return out;
}

/** Entrada del analista crítico desde la tesis y sus afirmaciones. */
export function criticaDesdeTesis(entrada: {
    ticker: string;
    afirmaciones: { statement: string; evidence: unknown[] }[];
    riesgos: string[];
    valorEstimado: number | null;
    precio: number | null;
    pesoEnCartera?: number;
    condicionSalida?: string | null;
    ultimaRevision?: string | null;
}): TesisParaCritica {
    return {
        ticker: entrada.ticker.toUpperCase(),
        supuestos: entrada.afirmaciones.map((a) => ({
            texto: a.statement,
            conFuente: Array.isArray(a.evidence) && a.evidence.length > 0,
        })),
        riesgos: entrada.riesgos.filter((r) => r.trim() !== ''),
        ...(finito(entrada.valorEstimado) && entrada.valorEstimado > 0
            ? { valorEstimado: entrada.valorEstimado }
            : {}),
        ...(finito(entrada.precio) && entrada.precio > 0 ? { precio: entrada.precio } : {}),
        ...(finito(entrada.pesoEnCartera) ? { pesoEnCartera: entrada.pesoEnCartera } : {}),
        ...(entrada.condicionSalida?.trim()
            ? { condicionSalida: entrada.condicionSalida.trim() }
            : {}),
        ...(entrada.ultimaRevision ? { ultimaRevision: entrada.ultimaRevision.slice(0, 10) } : {}),
    };
}

/** Cadena del historial verificable sobre las entradas del diario. */
export function historialDesdeDiario(entradas: EntradaDiario[]): RegistroVerificable[] {
    const ordenadas = [...entradas].sort((a, b) => a.fecha.localeCompare(b.fecha) || a.id.localeCompare(b.id));
    const registros: RegistroVerificable[] = [];
    for (const e of ordenadas) {
        const contenido = [e.id, e.ticker, e.accion, e.confianza,
            e.precio ?? '', e.revisarEl ?? '', e.acierto ?? '', e.rentabilidad ?? ''].join('|');
        registros.push(sellarRegistro(contenido, e.fecha, registros[registros.length - 1] ?? null));
    }
    return registros;
}
