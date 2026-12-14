/**
 * Diferenciadores P13 de cartera: gemelo financiero, simulador del pasado,
 * índices personales e informe mensual.
 *
 * Funciones puras sobre datos que la app ya tiene (posiciones, series de
 * precios, movimientos). Nunca inventan cifras: con entrada insuficiente
 * devuelven `sin_datos` en vez de un número fingido. Superficie de usuario
 * tras `DIFERENCIADORES_P13_ENABLED` (ver `lib/config/diferenciadores.ts`).
 */

export interface PosicionGemelo {
    ticker: string;
    /** Valor actual en la moneda de la cartera. */
    valor: number;
    sector?: string;
    /** Peso objetivo 0..1 si el usuario lo definió. */
    pesoObjetivo?: number;
}

export interface EscenarioGemelo {
    nombre: string;
    /** Choque por ticker, en tanto por uno (-0.2 = -20 %). */
    choquesPorTicker?: Record<string, number>;
    /** Choque por sector, en tanto por uno. */
    choquesPorSector?: Record<string, number>;
    /** Choque general aplicado a lo no cubierto por ticker/sector. */
    choqueGeneral?: number;
}

export interface ResultadoEscenario {
    nombre: string;
    valorAntes: number;
    valorDespues: number;
    variacion: number;
    /** Contribución de cada posición a la variación, de mayor a menor caída. */
    contribuciones: { ticker: string; variacion: number }[];
}

export interface GemeloFinanciero {
    estado: 'ok' | 'sin_datos';
    valorTotal: number;
    /** Peso real 0..1 por ticker. */
    pesos: Record<string, number>;
    /** Desviación peso real - objetivo, solo donde hay objetivo. */
    desviaciones: { ticker: string; peso: number; objetivo: number; desviacion: number }[];
    /** Operaciones para volver al objetivo sin aportar ni retirar dinero. */
    rebalanceo: { ticker: string; importe: number }[];
    escenarios: ResultadoEscenario[];
}

/**
 * Gemelo financiero: réplica de la cartera para probar escenarios y
 * rebalanceos sin tocar la cartera real.
 */
export function gemeloFinanciero(
    posiciones: PosicionGemelo[],
    escenarios: EscenarioGemelo[] = [],
): GemeloFinanciero {
    const validas = posiciones.filter((p) => Number.isFinite(p.valor) && p.valor > 0);
    const valorTotal = validas.reduce((s, p) => s + p.valor, 0);
    if (validas.length === 0 || valorTotal <= 0) {
        return { estado: 'sin_datos', valorTotal: 0, pesos: {}, desviaciones: [], rebalanceo: [], escenarios: [] };
    }
    const pesos: Record<string, number> = {};
    for (const p of validas) pesos[p.ticker] = (pesos[p.ticker] ?? 0) + p.valor / valorTotal;

    const desviaciones = validas
        .filter((p) => p.pesoObjetivo !== undefined && Number.isFinite(p.pesoObjetivo))
        .map((p) => {
            const peso = pesos[p.ticker] ?? 0;
            const objetivo = p.pesoObjetivo as number;
            return { ticker: p.ticker, peso, objetivo, desviacion: peso - objetivo };
        })
        .sort((a, b) => Math.abs(b.desviacion) - Math.abs(a.desviacion));

    // Rebalanceo solo si los objetivos suman ~1: si no, no se inventa el resto.
    const sumaObjetivos = desviaciones.reduce((s, d) => s + d.objetivo, 0);
    const rebalanceo = desviaciones.length === validas.length && Math.abs(sumaObjetivos - 1) < 0.01
        ? desviaciones
            .map((d) => ({ ticker: d.ticker, importe: (d.objetivo - d.peso) * valorTotal }))
            .filter((r) => Math.abs(r.importe) >= 0.01)
            .sort((a, b) => a.importe - b.importe)
        : [];

    const resultados = escenarios.map((esc) => {
        const contribuciones = validas.map((p) => {
            const choque = esc.choquesPorTicker?.[p.ticker]
                ?? (p.sector ? esc.choquesPorSector?.[p.sector] : undefined)
                ?? esc.choqueGeneral
                ?? 0;
            return { ticker: p.ticker, variacion: p.valor * choque };
        }).sort((a, b) => a.variacion - b.variacion);
        const variacion = contribuciones.reduce((s, c) => s + c.variacion, 0);
        return {
            nombre: esc.nombre,
            valorAntes: valorTotal,
            valorDespues: valorTotal + variacion,
            variacion,
            contribuciones,
        };
    });

    return { estado: 'ok', valorTotal, pesos, desviaciones, rebalanceo, escenarios: resultados };
}

export interface PuntoSerie {
    /** Fecha ISO (yyyy-mm-dd). */
    fecha: string;
    precio: number;
}

export interface ResultadoSimuladorPasado {
    estado: 'ok' | 'sin_datos';
    aportado: number;
    valorFinal: number;
    rentabilidadTotal: number | null;
    /** Rentabilidad anualizada sobre el capital aportado (aprox. por fechas). */
    rentabilidadAnualizada: number | null;
    /** Peor caída desde máximo del valor de la posición simulada, 0..1. */
    maxCaida: number | null;
    compras: number;
}

/**
 * Simulador del pasado: qué habría pasado aportando `aportacion` cada
 * `cadaDias` días (o una sola vez si `cadaDias` es 0) sobre una serie real
 * de precios. Sin serie suficiente devuelve `sin_datos`, nunca una curva
 * inventada.
 */
export function simuladorPasado(
    serie: PuntoSerie[],
    aportacion: number,
    cadaDias: number,
): ResultadoSimuladorPasado {
    const puntos = [...serie]
        .filter((p) => Number.isFinite(p.precio) && p.precio > 0 && !Number.isNaN(Date.parse(p.fecha)))
        .sort((a, b) => a.fecha.localeCompare(b.fecha));
    const vacio: ResultadoSimuladorPasado = {
        estado: 'sin_datos', aportado: 0, valorFinal: 0,
        rentabilidadTotal: null, rentabilidadAnualizada: null, maxCaida: null, compras: 0,
    };
    if (puntos.length < 2 || !(aportacion > 0)) return vacio;

    let participaciones = 0;
    let aportado = 0;
    let compras = 0;
    let proximaCompra = Date.parse(puntos[0].fecha);
    let maximo = 0;
    let maxCaida = 0;
    for (const punto of puntos) {
        const t = Date.parse(punto.fecha);
        if (t >= proximaCompra) {
            participaciones += aportacion / punto.precio;
            aportado += aportacion;
            compras += 1;
            proximaCompra = cadaDias > 0 ? t + cadaDias * 86_400_000 : Number.POSITIVE_INFINITY;
        }
        const valor = participaciones * punto.precio;
        if (valor > maximo) maximo = valor;
        if (maximo > 0) maxCaida = Math.max(maxCaida, 1 - valor / maximo);
    }
    const ultimo = puntos[puntos.length - 1];
    const valorFinal = participaciones * ultimo.precio;
    const dias = (Date.parse(ultimo.fecha) - Date.parse(puntos[0].fecha)) / 86_400_000;
    const rentabilidadTotal = aportado > 0 ? valorFinal / aportado - 1 : null;
    const rentabilidadAnualizada = rentabilidadTotal !== null && dias >= 30
        ? Math.pow(1 + rentabilidadTotal, 365 / dias) - 1
        : null;
    return {
        estado: 'ok', aportado, valorFinal, rentabilidadTotal,
        rentabilidadAnualizada, maxCaida, compras,
    };
}

export interface ComponenteIndicePersonal {
    ticker: string;
    peso: number;
    serie: PuntoSerie[];
}

export interface ResultadoIndicePersonal {
    estado: 'ok' | 'sin_datos';
    /** Serie del índice en base 100 en la primera fecha común. */
    serie: { fecha: string; valor: number }[];
    rentabilidadTotal: number | null;
    /** Tickers excluidos por no tener serie en las fechas comunes. */
    excluidos: string[];
}

/**
 * Índice personal: cesta ponderada del usuario en base 100, con los pesos
 * renormalizados solo sobre componentes con datos en cada fecha común. Si
 * un componente no tiene precio en una fecha, esa fecha no se fabrica: se
 * usa la intersección de fechas de los componentes válidos.
 */
export function indicePersonal(componentes: ComponenteIndicePersonal[]): ResultadoIndicePersonal {
    const validos = componentes.filter((c) => c.peso > 0 && c.serie.length >= 2);
    const excluidos = componentes.filter((c) => !validos.includes(c)).map((c) => c.ticker);
    if (validos.length === 0) return { estado: 'sin_datos', serie: [], rentabilidadTotal: null, excluidos };

    const porTicker = new Map<string, Map<string, number>>();
    for (const c of validos) {
        porTicker.set(c.ticker, new Map(c.serie.filter((p) => p.precio > 0).map((p) => [p.fecha, p.precio])));
    }
    let fechas = [...(porTicker.get(validos[0].ticker)?.keys() ?? [])];
    for (const c of validos.slice(1)) {
        const suyas = porTicker.get(c.ticker);
        fechas = fechas.filter((f) => suyas?.has(f));
    }
    fechas.sort();
    if (fechas.length < 2) {
        return { estado: 'sin_datos', serie: [], rentabilidadTotal: null, excluidos: componentes.map((c) => c.ticker) };
    }
    const sumaPesos = validos.reduce((s, c) => s + c.peso, 0);
    const base = fechas[0];
    const serie = fechas.map((fecha) => {
        let valor = 0;
        for (const c of validos) {
            const precios = porTicker.get(c.ticker) as Map<string, number>;
            valor += (c.peso / sumaPesos) * ((precios.get(fecha) as number) / (precios.get(base) as number));
        }
        return { fecha, valor: valor * 100 };
    });
    return {
        estado: 'ok',
        serie,
        rentabilidadTotal: serie[serie.length - 1].valor / 100 - 1,
        excluidos,
    };
}

export interface MovimientoMes {
    fecha: string;
    tipo: 'aportacion' | 'retirada' | 'dividendo' | 'compra' | 'venta';
    ticker?: string;
    importe: number;
}

export interface InformeMensual {
    estado: 'ok' | 'sin_datos';
    /** yyyy-mm */
    mes: string;
    valorInicial: number | null;
    valorFinal: number | null;
    aportadoNeto: number;
    dividendos: number;
    /** Ganancia del mes descontando aportaciones netas; null sin valores. */
    ganancia: number | null;
    rentabilidad: number | null;
    operaciones: number;
    /** Ticker con mayor importe operado en el mes, si lo hay. */
    tickerMasActivo: string | null;
}

/**
 * Informe mensual: resumen honesto del mes. La ganancia se calcula solo si
 * hay valor inicial y final reales; sin ellos se informa de flujos y se
 * deja la rentabilidad en null (no se estima).
 */
export function informeMensual(
    mes: string,
    movimientos: MovimientoMes[],
    valorInicial: number | null,
    valorFinal: number | null,
): InformeMensual {
    if (!/^\d{4}-\d{2}$/.test(mes)) {
        return {
            estado: 'sin_datos', mes, valorInicial, valorFinal, aportadoNeto: 0,
            dividendos: 0, ganancia: null, rentabilidad: null, operaciones: 0, tickerMasActivo: null,
        };
    }
    const delMes = movimientos.filter((m) => m.fecha.startsWith(mes) && Number.isFinite(m.importe));
    let aportadoNeto = 0;
    let dividendos = 0;
    let operaciones = 0;
    const porTicker = new Map<string, number>();
    for (const m of delMes) {
        if (m.tipo === 'aportacion') aportadoNeto += Math.abs(m.importe);
        else if (m.tipo === 'retirada') aportadoNeto -= Math.abs(m.importe);
        else if (m.tipo === 'dividendo') dividendos += Math.abs(m.importe);
        else {
            operaciones += 1;
            if (m.ticker) porTicker.set(m.ticker, (porTicker.get(m.ticker) ?? 0) + Math.abs(m.importe));
        }
    }
    const tickerMasActivo = [...porTicker.entries()].sort((a, b) => b[1] - a[1])[0]?.[0] ?? null;
    const ganancia = valorInicial !== null && valorFinal !== null
        ? valorFinal - valorInicial - aportadoNeto
        : null;
    const base = valorInicial !== null ? valorInicial + Math.max(aportadoNeto, 0) : null;
    const rentabilidad = ganancia !== null && base !== null && base > 0 ? ganancia / base : null;
    return {
        estado: delMes.length > 0 || valorFinal !== null ? 'ok' : 'sin_datos',
        mes, valorInicial, valorFinal, aportadoNeto, dividendos,
        ganancia, rentabilidad, operaciones, tickerMasActivo,
    };
}
