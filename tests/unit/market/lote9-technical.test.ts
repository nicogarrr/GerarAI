import { describe, expect, it } from 'vitest';
import { adx, cleanBars, dailyPivots, fibonacci, rangeBars, sma, structure, type TechnicalBar } from '@/lib/market/technical';

function barra(dia: string, close: number, spread = 1): TechnicalBar {
  return { date: dia, close, open: close, high: close + spread, low: close - spread, volume: 1000 };
}

/** n dias consecutivos terminando en fin, cierre = base + pendiente*i. */
function serie(n: number, fin: string, base: number, pendiente: number): TechnicalBar[] {
  const out: TechnicalBar[] = [];
  const end = new Date(`${fin}T00:00:00Z`);
  for (let i = n - 1; i >= 0; i--) {
    const d = new Date(end);
    d.setUTCDate(d.getUTCDate() - i);
    out.push(barra(d.toISOString().slice(0, 10), base + pendiente * (n - 1 - i)));
  }
  return out;
}

describe('lote 9: cleanBars', () => {
  it('deduplica por fecha, ordena y descarta barras invalidas', () => {
    const barras = cleanBars([
      barra('2026-01-03', 103),
      barra('2026-01-02', 102),
      barra('2026-01-03', 199), // duplicada: gana la ultima
      { date: '10-01-2026', close: 1, volume: 1 }, // formato no ISO
      barra('2026-02-30', 1), // fecha inexistente
      barra('2026-01-04', 0), // cierre cero
      barra('2026-01-05', -5), // cierre negativo
      barra('2026-01-06', Number.NaN), // cierre no finito
    ]);
    expect(barras.map((b) => b.date)).toEqual(['2026-01-02', '2026-01-03']);
    expect(barras[1].close).toBe(199);
  });
});

describe('lote 9: rangeBars anclado a la ultima barra', () => {
  const barras = serie(400, '2026-12-10', 100, 0.1);
  it('vacio devuelve vacio', () => {
    expect(rangeBars([], '1M')).toEqual([]);
  });
  it('1M mira 31 dias atras desde la ultima barra', () => {
    const rango = rangeBars(barras, '1M');
    expect(rango.at(-1)!.date).toBe('2026-12-10');
    expect(rango[0].date >= '2026-11-09').toBe(true);
    expect(rango.length).toBe(32);
  });
  it('6M y 1A usan ventanas de 183 y 366 dias', () => {
    expect(rangeBars(barras, '6M')[0].date >= '2026-06-10').toBe(true);
    expect(rangeBars(barras, '1A')[0].date >= '2025-12-09').toBe(true);
    expect(rangeBars(barras, '1A').length).toBe(367);
  });
  it('YTD empieza el 1 de enero del ano de la ultima barra', () => {
    const rango = rangeBars(barras, 'YTD');
    expect(rango[0].date >= '2026-01-01').toBe(true);
    expect(rango.length).toBe(344);
  });
});

describe('lote 9: dailyPivots', () => {
  it('sin barras o sin OHLC devuelve vacio', () => {
    expect(dailyPivots([])).toEqual([]);
    expect(dailyPivots([{ date: '2026-12-10', close: 100, volume: 1 }])).toEqual([]);
  });
  it('calcula R2/R1/S1/S2 de la ultima barra', () => {
    const niveles = dailyPivots([{ date: '2026-12-10', close: 105, open: 100, high: 110, low: 95, volume: 1 }]);
    const porLabel = Object.fromEntries(niveles.map((n) => [n.label, n.price]));
    expect(porLabel.R1).toBeCloseTo(2 * ((110 + 95 + 105) / 3) - 95);
    expect(porLabel.S1).toBeCloseTo(2 * ((110 + 95 + 105) / 3) - 110);
    expect(niveles.every((n) => n.price > 0)).toBe(true);
  });
});

describe('lote 9: sma', () => {
  it('periodo invalido o historial corto es null', () => {
    expect(sma(serie(10, '2026-12-10', 100, 1), 0)).toBeNull();
    expect(sma(serie(10, '2026-12-10', 100, 1), 2.5)).toBeNull();
    expect(sma(serie(10, '2026-12-10', 100, 1), 20)).toBeNull();
  });
  it('media de los ultimos N cierres', () => {
    expect(sma(serie(10, '2026-12-10', 100, 1), 10)).toBeCloseTo(104.5);
  });
});

describe('lote 9: adx (Wilder)', () => {
  it('historial corto o sin OHLC es null', () => {
    expect(adx(serie(10, '2026-12-10', 100, 1), 14)).toBeNull();
    expect(adx(serie(30, '2026-12-10', 100, 1).map((b) => ({ ...b, open: null })), 14)).toBeNull();
  });
  it('periodo invalido es null', () => {
    expect(adx(serie(30, '2026-12-10', 100, 1), 1)).toBeNull();
  });
  it('tendencia alcista constante da ADX alto acotado en 100', () => {
    const valor = adx(serie(60, '2026-12-10', 100, 1), 14);
    expect(valor).not.toBeNull();
    expect(valor!).toBeGreaterThan(0);
    expect(valor!).toBeLessThanOrEqual(100);
  });
  it('serie plana (high=low=close) da ADX 0, no NaN', () => {
    const planas = serie(40, '2026-12-10', 100, 0).map((b) => ({ ...b, high: 100, low: 100 }));
    expect(adx(planas, 14)).toBe(0);
  });
});

describe('lote 9: structure', () => {
  it('menos de 20 barras o sin OHLC es Sin datos', () => {
    expect(structure(serie(19, '2026-12-10', 100, 1))).toBe('Sin datos');
    const sinOHLC = serie(20, '2026-12-10', 100, 1).map((b) => ({ ...b, high: null }));
    expect(structure(sinOHLC)).toBe('Sin datos');
  });
  it('maximos y minimos crecientes: Alcista', () => {
    expect(structure(serie(20, '2026-12-10', 100, 2))).toBe('Alcista');
  });
  it('maximos y minimos decrecientes: Bajista', () => {
    expect(structure(serie(20, '2026-12-10', 200, -2))).toBe('Bajista');
  });
  it('ventanas cruzadas: Mixta', () => {
    const sube = serie(10, '2026-11-30', 100, 2);
    sube[5] = { ...sube[5], high: 200 }; // pico: maximo previo por encima del reciente
    const lateral = serie(10, '2026-12-10', 120, -0.5);
    expect(structure([...sube, ...lateral])).toBe('Mixta');
  });
});

describe('lote 9: fibonacci', () => {
  it('menos de 2 barras, sin OHLC o high<=low devuelve vacio', () => {
    expect(fibonacci(serie(1, '2026-12-10', 100, 0))).toEqual([]);
    expect(fibonacci([{ date: '2026-12-10', close: 100, volume: 1 }, barra('2026-12-11', 101)])).toEqual([]);
    const planas = serie(5, '2026-12-10', 100, 0).map((b) => ({ ...b, high: 100, low: 100 }));
    expect(fibonacci(planas)).toEqual([]);
  });
  it('devuelve los 5 retrocesos entre el minimo y el maximo visibles', () => {
    const niveles = fibonacci(serie(30, '2026-12-10', 100, 1));
    expect(niveles.map((n) => n.ratio)).toEqual([0.236, 0.382, 0.5, 0.618, 0.786]);
    for (const n of niveles) {
      expect(n.price).toBeLessThan(130);
      expect(n.price).toBeGreaterThan(99);
    }
  });
});
