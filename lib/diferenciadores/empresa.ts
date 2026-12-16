import { createTranslator } from '@/lib/i18n/translate';
/**
 * Diferenciadores P13 de empresa: mapa de dependencias, radar de
 * fundamentales, biblioteca y directivos.
 *
 * Funciones puras sobre relaciones y fundamentales que la app ya recoge.
 * Sin datos suficientes devuelven `sin_datos`; ningún score se rellena con
 * valores por defecto disfrazados de dato. Superficie tras
 * `DIFERENCIADORES_P13_ENABLED` (ver `lib/config/diferenciadores.ts`).
 */

export interface RelacionDependencia {
    /** Empresa que depende. */
    de: string;
    /** Empresa de la que depende (cliente, proveedor, socio). */
    hacia: string;
    tipo: 'cliente' | 'proveedor' | 'socio';
    /** Peso de la relación 0..1 (p. ej. % de ingresos o de coste). */
    peso: number;
}

export interface MapaDependencias {
    estado: 'ok' | 'sin_datos';
    /** Exposición directa + indirecta de la cartera a cada empresa, 0..1. */
    exposicion: { ticker: string; directa: number; indirecta: number; total: number }[];
    /** Dependencias con peso alto (>= 25 %) dentro de la cartera. */
    concentraciones: RelacionDependencia[];
}

/**
 * Mapa de dependencias: cuánto depende la cartera, directa e
 * indirectamente (un nivel: clientes/proveedores de las participadas), de
 * cada empresa. La exposición indirecta es peso en cartera × peso de la
 * relación; no se encadenan niveles sin datos que los sostengan.
 */
export function mapaDependencias(
    pesosCartera: Record<string, number>,
    relaciones: RelacionDependencia[],
): MapaDependencias {
    const tickers = Object.keys(pesosCartera).filter((t) => pesosCartera[t] > 0);
    if (tickers.length === 0) return { estado: 'sin_datos', exposicion: [], concentraciones: [] };
    const directa = new Map<string, number>();
    const indirecta = new Map<string, number>();
    for (const t of tickers) directa.set(t, pesosCartera[t]);
    const concentraciones: RelacionDependencia[] = [];
    for (const r of relaciones) {
        if (!(r.peso > 0) || r.peso > 1) continue;
        const pesoCartera = pesosCartera[r.de];
        if (pesoCartera === undefined || pesoCartera <= 0) continue;
        indirecta.set(r.hacia, (indirecta.get(r.hacia) ?? 0) + pesoCartera * r.peso);
        if (r.peso >= 0.25) concentraciones.push(r);
    }
    const todos = new Set([...directa.keys(), ...indirecta.keys()]);
    const exposicion = [...todos]
        .map((ticker) => {
            const d = directa.get(ticker) ?? 0;
            const i = indirecta.get(ticker) ?? 0;
            return { ticker, directa: d, indirecta: i, total: d + i };
        })
        .sort((a, b) => b.total - a.total);
    return { estado: 'ok', exposicion, concentraciones };
}

export interface FundamentalesEmpresa {
    ticker: string;
    /** Crecimiento de ingresos interanual, tanto por uno. */
    crecimientoIngresos?: number;
    /** Margen operativo 0..1. */
    margenOperativo?: number;
    /** Rentabilidad sobre capital empleado 0..1. */
    roce?: number;
    /** Deuda neta / EBITDA; negativo = caja neta. */
    deudaNetaEbitda?: number;
    /** FCF / beneficio neto (conversión a caja). */
    conversionFcf?: number;
    /** Dilución anual de acciones, tanto por uno (positivo = diluye). */
    dilucion?: number;
}

export interface RadarEmpresa {
    ticker: string;
    estado: 'ok' | 'sin_datos';
    /** 0..100 sobre los factores con dato; null si faltan casi todos. */
    puntuacion: number | null;
    factoresConDato: number;
    /** Alertas de deterioro o fragilidad detectadas. */
    alertas: string[];
}

function acotar(valor: number, min: number, max: number): number {
    return Math.min(max, Math.max(min, valor));
}

/**
 * Radar de fundamentales: puntuación transparente por factores con dato
 * (cada factor 0..100 con su escala escrita) y alertas duras. Con menos de
 * 3 factores no hay puntuación: sería fingir precisión.
 */
export function radarFundamentales(empresa: FundamentalesEmpresa): RadarEmpresa {
    const factores: number[] = [];
    const alertas: string[] = [];
    if (empresa.crecimientoIngresos !== undefined) {
        factores.push(acotar(50 + empresa.crecimientoIngresos * 200, 0, 100));
        if (empresa.crecimientoIngresos < 0) alertas.push('ingresos_en_caida');
    }
    if (empresa.margenOperativo !== undefined) {
        factores.push(acotar(empresa.margenOperativo * 250, 0, 100));
        if (empresa.margenOperativo < 0) alertas.push('margen_operativo_negativo');
    }
    if (empresa.roce !== undefined) {
        factores.push(acotar(empresa.roce * 400, 0, 100));
    }
    if (empresa.deudaNetaEbitda !== undefined) {
        factores.push(acotar(100 - Math.max(empresa.deudaNetaEbitda, 0) * 20, 0, 100));
        if (empresa.deudaNetaEbitda > 4) alertas.push('deuda_alta');
    }
    if (empresa.conversionFcf !== undefined) {
        factores.push(acotar(empresa.conversionFcf * 80, 0, 100));
        if (empresa.conversionFcf < 0.5) alertas.push('beneficio_sin_caja');
    }
    if (empresa.dilucion !== undefined) {
        factores.push(acotar(100 - Math.max(empresa.dilucion, 0) * 1000, 0, 100));
        if (empresa.dilucion > 0.03) alertas.push('dilucion_alta');
    }
    if (factores.length < 3) {
        return { ticker: empresa.ticker, estado: 'sin_datos', puntuacion: null, factoresConDato: factores.length, alertas };
    }
    return {
        ticker: empresa.ticker,
        estado: 'ok',
        puntuacion: factores.reduce((s, f) => s + f, 0) / factores.length,
        factoresConDato: factores.length,
        alertas,
    };
}

export interface DocumentoBiblioteca {
    id: string;
    titulo: string;
    texto: string;
    ticker?: string;
    etiquetas?: string[];
    fecha?: string;
}

export interface ResultadoBiblioteca {
    id: string;
    titulo: string;
    /** Relevancia TF simple sobre título (×3) y texto. */
    relevancia: number;
}

function normalizar(texto: string): string {
    return texto.toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '');
}

/**
 * Biblioteca personal: búsqueda por términos (sin acentos) sobre los
 * documentos del usuario —tesis, cartas, notas— con filtro opcional por
 * ticker o etiqueta. Sin coincidencias devuelve lista vacía, no relleno.
 */
export function buscarEnBiblioteca(
    documentos: DocumentoBiblioteca[],
    consulta: string,
    filtro: { ticker?: string; etiqueta?: string } = {},
): ResultadoBiblioteca[] {
    const terminos = normalizar(consulta).split(/[^a-z0-9]+/).filter((t) => t.length >= 2);
    if (terminos.length === 0) return [];
    const resultados: ResultadoBiblioteca[] = [];
    for (const doc of documentos) {
        if (filtro.ticker && doc.ticker !== filtro.ticker) continue;
        if (filtro.etiqueta && !(doc.etiquetas ?? []).includes(filtro.etiqueta)) continue;
        const titulo = normalizar(doc.titulo);
        const texto = normalizar(doc.texto);
        let relevancia = 0;
        for (const termino of terminos) {
            relevancia += 3 * titulo.split(termino).length - 3;
            relevancia += texto.split(termino).length - 1;
        }
        if (relevancia > 0) resultados.push({ id: doc.id, titulo: doc.titulo, relevancia });
    }
    return resultados.sort((a, b) => b.relevancia - a.relevancia);
}

/** Duplicados exactos de biblioteca por título+texto normalizados. */
export function duplicadosBiblioteca(documentos: DocumentoBiblioteca[]): string[][] {
    const porClave = new Map<string, string[]>();
    for (const doc of documentos) {
        const clave = `${normalizar(doc.titulo)}|${normalizar(doc.texto)}`;
        porClave.set(clave, [...(porClave.get(clave) ?? []), doc.id]);
    }
    return [...porClave.values()].filter((ids) => ids.length > 1);
}

export interface Directivo {
    nombre: string;
    cargo: string;
    /** Años en el cargo. */
    antiguedadAnios?: number;
    /** Participación en la empresa, tanto por uno. */
    participacion?: number;
    /** Compras netas de acciones propias en el último año (importe, + compra). */
    comprasNetasAnio?: number;
    /** Retribución total anual y beneficio neto de la empresa, misma moneda. */
    retribucion?: number;
    beneficioNetoEmpresa?: number;
}

export interface EvaluacionDirectivos {
    estado: 'ok' | 'sin_datos';
    /** 0..100 de alineación con el accionista; null sin datos bastantes. */
    alineacion: number | null;
    senales: string[];
    directivosConDato: number;
}

/**
 * Directivos: alineación con el accionista a partir de hechos observables
 * (participación, compras propias, antigüedad, retribución frente a
 * beneficio). No puntúa personas sin datos: con menos de dos señales
 * observables devuelve `sin_datos`.
 */
export function evaluarDirectivos(directivos: Directivo[], locale: 'es' | 'en' = 'es'): EvaluacionDirectivos {
    const t = createTranslator(locale);
    const senales: string[] = [];
    const factores: number[] = [];
    let conDato = 0;
    for (const d of directivos) {
        let tieneDato = false;
        if (d.participacion !== undefined) {
            tieneDato = true;
            factores.push(acotar(d.participacion * 5000, 0, 100));
            if (d.participacion >= 0.01) senales.push(t('portfolio.laboratorio.directivos.participacion', { name: d.nombre }));
        }
        if (d.comprasNetasAnio !== undefined && d.comprasNetasAnio !== 0) {
            tieneDato = true;
            factores.push(d.comprasNetasAnio > 0 ? 85 : 25);
            senales.push(t(d.comprasNetasAnio > 0
                ? 'portfolio.laboratorio.directivos.compra'
                : 'portfolio.laboratorio.directivos.vende', { name: d.nombre }));
        }
        if (d.antiguedadAnios !== undefined) {
            tieneDato = true;
            factores.push(acotar(d.antiguedadAnios * 12, 0, 100));
            if (d.antiguedadAnios < 1) senales.push(t('portfolio.laboratorio.directivos.recien', { name: d.nombre }));
        }
        if (d.retribucion !== undefined && d.beneficioNetoEmpresa !== undefined && d.beneficioNetoEmpresa > 0) {
            tieneDato = true;
            const ratio = d.retribucion / d.beneficioNetoEmpresa;
            factores.push(acotar(100 - ratio * 5000, 0, 100));
            if (ratio > 0.01) senales.push(t('portfolio.laboratorio.directivos.retribucion', { name: d.nombre }));
        }
        if (tieneDato) conDato += 1;
    }
    if (factores.length < 2) {
        return { estado: 'sin_datos', alineacion: null, senales, directivosConDato: conDato };
    }
    return {
        estado: 'ok',
        alineacion: factores.reduce((s, f) => s + f, 0) / factores.length,
        senales,
        directivosConDato: conDato,
    };
}
