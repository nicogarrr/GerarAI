import { createTranslator } from '@/lib/i18n/translate';
/**
 * Diferenciadores P13 de tesis: diario de decisiones, analista crítico,
 * detector de expectativas e historial verificable.
 *
 * Funciones puras y deterministas sobre lo que el usuario ya escribió en
 * sus tesis y decisiones. El analista crítico no usa un modelo: caza
 * huecos estructurales (supuestos sin fuente, sin margen de seguridad,
 * sin fecha de revisión) para que la revisión sea honesta. Sin datos
 * suficientes se devuelve `sin_datos`, nunca un veredicto inventado.
 * Superficie tras `DIFERENCIADORES_P13_ENABLED`.
 */

export interface EntradaDiario {
    id: string;
    ticker: string;
    /** Fecha ISO de la decisión. */
    fecha: string;
    accion: 'comprar' | 'vender' | 'mantener' | 'descartar';
    /** Confianza declarada 0..1 al decidir. */
    confianza: number;
    /** Precio al decidir, si se registró. */
    precio?: number;
    /** Fecha ISO en la que toca revisar la decisión. */
    revisarEl?: string;
    /** Resultado al revisar: acertó o no, según el criterio del usuario. */
    acierto?: boolean;
    /** Rentabilidad de la decisión al revisarla, tanto por uno. */
    rentabilidad?: number;
}

export interface ResumenDiario {
    estado: 'ok' | 'sin_datos';
    total: number;
    /** Decisiones cuya revisión ya venció y siguen sin resultado. */
    revisionesVencidas: string[];
    revisadas: number;
    tasaAcierto: number | null;
    /** Confianza media declarada en las revisadas. */
    confianzaMedia: number | null;
    /**
     * Calibración: confianza media - tasa de acierto. Positivo = exceso de
     * confianza; negativo = prudencia excesiva. Null sin revisadas.
     */
    sesgoConfianza: number | null;
    rentabilidadMedia: number | null;
}

/** Diario de decisiones: qué toca revisar y si la confianza estaba calibrada. */
export function resumenDiario(entradas: EntradaDiario[], hoy: string): ResumenDiario {
    if (entradas.length === 0) {
        return {
            estado: 'sin_datos', total: 0, revisionesVencidas: [], revisadas: 0,
            tasaAcierto: null, confianzaMedia: null, sesgoConfianza: null, rentabilidadMedia: null,
        };
    }
    const revisionesVencidas = entradas
        .filter((e) => e.acierto === undefined && e.revisarEl !== undefined && e.revisarEl <= hoy)
        .map((e) => e.id);
    const revisadas = entradas.filter((e) => e.acierto !== undefined);
    const tasaAcierto = revisadas.length > 0
        ? revisadas.filter((e) => e.acierto).length / revisadas.length
        : null;
    const confianzaMedia = revisadas.length > 0
        ? revisadas.reduce((s, e) => s + e.confianza, 0) / revisadas.length
        : null;
    const conRentabilidad = revisadas.filter((e) => e.rentabilidad !== undefined);
    return {
        estado: 'ok',
        total: entradas.length,
        revisionesVencidas,
        revisadas: revisadas.length,
        tasaAcierto,
        confianzaMedia,
        sesgoConfianza: tasaAcierto !== null && confianzaMedia !== null
            ? confianzaMedia - tasaAcierto
            : null,
        rentabilidadMedia: conRentabilidad.length > 0
            ? conRentabilidad.reduce((s, e) => s + (e.rentabilidad as number), 0) / conRentabilidad.length
            : null,
    };
}

export interface TesisParaCritica {
    ticker: string;
    /** Supuestos clave con si llevan fuente citada. */
    supuestos: { texto: string; conFuente: boolean }[];
    /** Valor estimado por acción y precio actual, si existen. */
    valorEstimado?: number;
    precio?: number;
    /** Peso en cartera 0..1 si ya se posee. */
    pesoEnCartera?: number;
    /** Riesgos escritos en la tesis. */
    riesgos: string[];
    /** Qué haría cambiar de opinión (condición de salida). */
    condicionSalida?: string;
    /** Fecha de última revisión ISO y fecha de hoy ISO. */
    ultimaRevision?: string;
}

export interface HallazgoCritico {
    nivel: 'alto' | 'medio' | 'bajo';
    codigo: string;
    detalle: string;
}

export interface CriticaTesis {
    estado: 'ok' | 'sin_datos';
    hallazgos: HallazgoCritico[];
    /** 0..100: 100 sin hallazgos. Es completitud de la tesis, no calidad. */
    completitud: number | null;
}

/**
 * Analista crítico: revisión estructural determinista de una tesis. No
 * opina si la empresa es buena; señala lo que falta para poder defenderla.
 */
export function analistaCritico(tesis: TesisParaCritica, hoy: string, locale: 'es' | 'en' = 'es'): CriticaTesis {
    const t = createTranslator(locale);
    if (tesis.supuestos.length === 0 && tesis.riesgos.length === 0) {
        return { estado: 'sin_datos', hallazgos: [], completitud: null };
    }
    const hallazgos: HallazgoCritico[] = [];
    const sinFuente = tesis.supuestos.filter((s) => !s.conFuente);
    if (tesis.supuestos.length === 0) {
        hallazgos.push({ nivel: 'alto', codigo: 'sin_supuestos', detalle: t('portfolio.laboratorio.critica.sinSupuestos') });
    } else if (sinFuente.length > 0) {
        hallazgos.push({
            nivel: sinFuente.length === tesis.supuestos.length ? 'alto' : 'medio',
            codigo: 'supuestos_sin_fuente',
            detalle: t('portfolio.laboratorio.critica.supuestosSinFuente', { count: sinFuente.length, total: tesis.supuestos.length }),
        });
    }
    if (tesis.valorEstimado !== undefined && tesis.precio !== undefined && tesis.precio > 0) {
        const margen = tesis.valorEstimado / tesis.precio - 1;
        if (margen < 0) {
            hallazgos.push({ nivel: 'alto', codigo: 'precio_sobre_valor', detalle: t('portfolio.laboratorio.critica.precioSobreValor') });
        } else if (margen < 0.15) {
            hallazgos.push({ nivel: 'medio', codigo: 'margen_estrecho', detalle: t('portfolio.laboratorio.critica.margenEstrecho') });
        }
    } else {
        hallazgos.push({ nivel: 'medio', codigo: 'sin_valoracion', detalle: t('portfolio.laboratorio.critica.sinValoracion') });
    }
    if (tesis.riesgos.length === 0) {
        hallazgos.push({ nivel: 'alto', codigo: 'sin_riesgos', detalle: t('portfolio.laboratorio.critica.sinRiesgos') });
    }
    if (!tesis.condicionSalida) {
        hallazgos.push({ nivel: 'medio', codigo: 'sin_condicion_salida', detalle: t('portfolio.laboratorio.critica.sinCondicion') });
    }
    if (tesis.pesoEnCartera !== undefined && tesis.pesoEnCartera > 0.2) {
        hallazgos.push({ nivel: 'medio', codigo: 'concentracion', detalle: t('portfolio.laboratorio.critica.concentracion') });
    }
    if (tesis.ultimaRevision) {
        const dias = (Date.parse(hoy) - Date.parse(tesis.ultimaRevision)) / 86_400_000;
        if (dias > 180) {
            hallazgos.push({ nivel: 'bajo', codigo: 'revision_antigua', detalle: t('portfolio.laboratorio.critica.revisionAntigua') });
        }
    } else {
        hallazgos.push({ nivel: 'bajo', codigo: 'sin_fecha_revision', detalle: t('portfolio.laboratorio.critica.sinFecha') });
    }
    const penalizacion = hallazgos.reduce(
        (s, h) => s + (h.nivel === 'alto' ? 25 : h.nivel === 'medio' ? 12 : 5), 0,
    );
    return { estado: 'ok', hallazgos, completitud: Math.max(0, 100 - penalizacion) };
}

export interface EntradaExpectativas {
    /** Capitalización o valor de empresa actual. */
    valorMercado: number;
    /** Flujo de caja libre anual actual (misma moneda). */
    fcfActual: number;
    /** Tasa de descuento anual, tanto por uno (0.09 = 9 %). */
    tasaDescuento: number;
    /** Años de crecimiento explícito antes del valor terminal. */
    anios?: number;
    /** Crecimiento terminal tras el periodo explícito. */
    crecimientoTerminal?: number;
    /** Crecimiento histórico del FCF, para contrastar si existe. */
    crecimientoHistorico?: number;
}

export interface ResultadoExpectativas {
    estado: 'ok' | 'sin_datos';
    /** Crecimiento anual del FCF que el precio ya descuenta. */
    crecimientoImplicito: number | null;
    veredicto: 'exigente' | 'razonable' | 'holgado' | 'sin_datos';
    detalle: string;
}

function valorDcf(fcf: number, crecimiento: number, descuento: number, anios: number, terminal: number): number {
    let valor = 0;
    let flujo = fcf;
    for (let i = 1; i <= anios; i += 1) {
        flujo *= 1 + crecimiento;
        valor += flujo / Math.pow(1 + descuento, i);
    }
    const valorTerminal = (flujo * (1 + terminal)) / Math.max(descuento - terminal, 0.001);
    return valor + valorTerminal / Math.pow(1 + descuento, anios);
}

/**
 * Detector de expectativas: DCF inverso. Dado el precio, resuelve por
 * bisección el crecimiento del FCF que el mercado ya está pagando y lo
 * contrasta con el histórico si se aporta. Investigación, no recomendación.
 */
export function detectorExpectativas(entrada: EntradaExpectativas, locale: 'es' | 'en' = 'es'): ResultadoExpectativas {
    const t = createTranslator(locale);
    const anios = entrada.anios ?? 10;
    const terminal = entrada.crecimientoTerminal ?? 0.025;
    if (!(entrada.valorMercado > 0) || !(entrada.fcfActual > 0)
        || !(entrada.tasaDescuento > terminal) || anios < 1) {
        return {
            estado: 'sin_datos', crecimientoImplicito: null, veredicto: 'sin_datos',
            detalle: t('portfolio.laboratorio.critica.faltanDatos'),
        };
    }
    let bajo = -0.5;
    let alto = 1.0;
    for (let i = 0; i < 80; i += 1) {
        const medio = (bajo + alto) / 2;
        if (valorDcf(entrada.fcfActual, medio, entrada.tasaDescuento, anios, terminal) < entrada.valorMercado) {
            bajo = medio;
        } else {
            alto = medio;
        }
    }
    const implicito = (bajo + alto) / 2;
    let veredicto: ResultadoExpectativas['veredicto'] = 'razonable';
    if (entrada.crecimientoHistorico !== undefined) {
        if (implicito > entrada.crecimientoHistorico + 0.05) veredicto = 'exigente';
        else if (implicito < entrada.crecimientoHistorico - 0.05) veredicto = 'holgado';
    } else if (implicito > 0.2) veredicto = 'exigente';
    else if (implicito < 0) veredicto = 'holgado';
    return {
        estado: 'ok',
        crecimientoImplicito: implicito,
        veredicto,
        detalle: t('portfolio.laboratorio.critica.descuenta', { pct: locale === 'en' ? (implicito * 100).toFixed(1) : (implicito * 100).toFixed(1).replace('.', ','), years: anios }),
    };
}

// SHA-256 puro (sin dependencias, usable en servidor y cliente) para la
// cadena del historial verificable. Verificado con vectores conocidos en
// los tests.
const K = [
    0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
    0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
    0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
    0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
    0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
    0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
    0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
    0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
];

export function sha256Hex(texto: string): string {
    const bytes = new TextEncoder().encode(texto);
    const bitLen = bytes.length * 8;
    const conRelleno = new Uint8Array(((bytes.length + 9 + 63) >> 6) << 6);
    conRelleno.set(bytes);
    conRelleno[bytes.length] = 0x80;
    const vista = new DataView(conRelleno.buffer);
    vista.setUint32(conRelleno.length - 4, bitLen >>> 0);
    vista.setUint32(conRelleno.length - 8, Math.floor(bitLen / 2 ** 32));
    let h = [0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19];
    const w = new Uint32Array(64);
    const rotr = (x: number, n: number) => (x >>> n) | (x << (32 - n));
    for (let bloque = 0; bloque < conRelleno.length; bloque += 64) {
        for (let i = 0; i < 16; i += 1) w[i] = vista.getUint32(bloque + i * 4);
        for (let i = 16; i < 64; i += 1) {
            const s0 = rotr(w[i - 15], 7) ^ rotr(w[i - 15], 18) ^ (w[i - 15] >>> 3);
            const s1 = rotr(w[i - 2], 17) ^ rotr(w[i - 2], 19) ^ (w[i - 2] >>> 10);
            w[i] = (w[i - 16] + s0 + w[i - 7] + s1) | 0;
        }
        let [a, b, c, d, e, f, g, hh] = h;
        for (let i = 0; i < 64; i += 1) {
            const s1 = rotr(e, 6) ^ rotr(e, 11) ^ rotr(e, 25);
            const ch = (e & f) ^ (~e & g);
            const t1 = (hh + s1 + ch + K[i] + w[i]) | 0;
            const s0 = rotr(a, 2) ^ rotr(a, 13) ^ rotr(a, 22);
            const maj = (a & b) ^ (a & c) ^ (b & c);
            const t2 = (s0 + maj) | 0;
            hh = g; g = f; f = e; e = (d + t1) | 0;
            d = c; c = b; b = a; a = (t1 + t2) | 0;
        }
        h = h.map((v, i) => (v + [a, b, c, d, e, f, g, hh][i]) | 0);
    }
    return h.map((v) => (v >>> 0).toString(16).padStart(8, '0')).join('');
}

export interface RegistroVerificable {
    /** Contenido canónico del registro (tesis, decisión, etc.). */
    contenido: string;
    fecha: string;
    /** Hash del registro anterior; '' en el primero. */
    hashAnterior: string;
    hash: string;
}

/** Añade un registro a la cadena del historial verificable. */
export function sellarRegistro(
    contenido: string,
    fecha: string,
    anterior: RegistroVerificable | null,
): RegistroVerificable {
    const hashAnterior = anterior?.hash ?? '';
    const hash = sha256Hex(`${hashAnterior}|${fecha}|${contenido}`);
    return { contenido, fecha, hashAnterior, hash };
}

export interface VerificacionHistorial {
    valido: boolean;
    total: number;
    /** Índice del primer registro manipulado o roto; null si todo cuadra. */
    primerFallo: number | null;
}

/**
 * Historial verificable: cadena de hashes de tesis/decisiones. Si alguien
 * edita un registro antiguo, la verificación lo detecta en ese índice.
 * Prueba integridad interna, no fecha cierta ante terceros.
 */
export function verificarHistorial(registros: RegistroVerificable[]): VerificacionHistorial {
    let hashAnterior = '';
    for (let i = 0; i < registros.length; i += 1) {
        const r = registros[i];
        const esperado = sha256Hex(`${r.hashAnterior}|${r.fecha}|${r.contenido}`);
        if (r.hashAnterior !== hashAnterior || r.hash !== esperado) {
            return { valido: false, total: registros.length, primerFallo: i };
        }
        hashAnterior = r.hash;
    }
    return { valido: true, total: registros.length, primerFallo: null };
}
