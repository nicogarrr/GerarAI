import { describe, expect, it } from 'vitest';
import {
  blackScholes,
  breakEven,
  intrinsicPerShare,
  maxGainPerShare,
  maxLossPerShare,
  payoffPerShare,
} from '@/lib/options-education/model';

describe('payoff al vencimiento (ejemplo K=100, prima=5)', () => {
  it('call comprada: pierde la prima bajo el strike y gana sin techo', () => {
    const call = { kind: 'call', side: 'long', strike: 100, premium: 5 } as const;
    expect(payoffPerShare(call, 80)).toBe(-5);
    expect(payoffPerShare(call, 100)).toBe(-5);
    expect(payoffPerShare(call, 105)).toBe(0);
    expect(payoffPerShare(call, 120)).toBe(15);
    expect(breakEven(call)).toBe(105);
    expect(maxLossPerShare(call)).toBe(5);
    expect(maxGainPerShare(call)).toBe(Infinity);
  });

  it('put comprada: gana si cae, pierde la prima si sube', () => {
    const put = { kind: 'put', side: 'long', strike: 100, premium: 5 } as const;
    expect(payoffPerShare(put, 80)).toBe(15);
    expect(payoffPerShare(put, 95)).toBe(0);
    expect(payoffPerShare(put, 120)).toBe(-5);
    expect(breakEven(put)).toBe(95);
    expect(maxLossPerShare(put)).toBe(5);
    expect(maxGainPerShare(put)).toBe(95);
  });

  it('vendida desnuda: ganancia capada a la prima, pérdida enorme o ilimitada', () => {
    const shortCall = { kind: 'call', side: 'short', strike: 100, premium: 5 } as const;
    expect(payoffPerShare(shortCall, 100)).toBe(5);
    expect(payoffPerShare(shortCall, 120)).toBe(-15);
    expect(maxGainPerShare(shortCall)).toBe(5);
    expect(maxLossPerShare(shortCall)).toBe(Infinity);
    const shortPut = { kind: 'put', side: 'short', strike: 100, premium: 5 } as const;
    expect(payoffPerShare(shortPut, 0)).toBe(-95);
    expect(maxLossPerShare(shortPut)).toBe(95);
  });

  it('intrínseco nunca es negativo', () => {
    expect(intrinsicPerShare('call', 100, 90)).toBe(0);
    expect(intrinsicPerShare('put', 100, 110)).toBe(0);
  });
});

describe('Black-Scholes contra el ejemplo de referencia de Hull', () => {
  // Hull: S=42, K=40, r=10 %, T=0,5 años, σ=20 % → call 4,76 · put 0,81.
  const base = { spot: 42, strike: 40, daysToExpiry: 182.5, impliedVol: 0.2, rate: 0.1 };

  it('precios call y put del ejemplo', () => {
    expect(blackScholes({ ...base, kind: 'call' }).price).toBeCloseTo(4.7594, 3);
    expect(blackScholes({ ...base, kind: 'put' }).price).toBeCloseTo(0.8086, 3);
  });

  it('griegas del ejemplo', () => {
    const call = blackScholes({ ...base, kind: 'call' });
    const put = blackScholes({ ...base, kind: 'put' });
    expect(call.delta).toBeCloseTo(0.7791, 3);
    expect(put.delta).toBeCloseTo(-0.2209, 3);
    expect(call.gamma).toBeCloseTo(0.05, 3);
    expect(call.thetaPerDay).toBeCloseTo(-0.01249, 4);
    expect(put.thetaPerDay).toBeCloseTo(-0.00207, 4);
    expect(call.vegaPerPoint).toBeCloseTo(0.08813, 4);
    expect(put.vegaPerPoint).toBeCloseTo(call.vegaPerPoint, 10);
  });

  it('paridad put-call: C − P = S − K·e^(−rT)', () => {
    const call = blackScholes({ ...base, kind: 'call' }).price;
    const put = blackScholes({ ...base, kind: 'put' }).price;
    expect(call - put).toBeCloseTo(42 - 40 * Math.exp(-0.1 * 0.5), 6);
  });

  it('al vencer (0 días) el valor es el intrínseco y theta/vega son 0', () => {
    const expired = blackScholes({ kind: 'call', spot: 120, strike: 100, daysToExpiry: 0, impliedVol: 0.3 });
    expect(expired.price).toBe(20);
    expect(expired.delta).toBe(1);
    expect(expired.thetaPerDay).toBe(0);
    const worthless = blackScholes({ kind: 'call', spot: 90, strike: 100, daysToExpiry: 0, impliedVol: 0.3 });
    expect(worthless.price).toBe(0);
    expect(worthless.delta).toBe(0);
  });

  it('theta cobra alquiler: con todo igual, menos días = menos valor', () => {
    const at = (days: number) =>
      blackScholes({ kind: 'call', spot: 100, strike: 100, daysToExpiry: days, impliedVol: 0.3 }).price;
    expect(at(30)).toBeGreaterThan(at(7));
    expect(at(7)).toBeGreaterThan(at(0));
  });

  it('IV crush: si la IV cae de 60 % a 30 % el valor se desploma sin moverse el precio', () => {
    const before = blackScholes({ kind: 'call', spot: 100, strike: 100, daysToExpiry: 30, impliedVol: 0.6 });
    const after = blackScholes({ kind: 'call', spot: 100, strike: 100, daysToExpiry: 30, impliedVol: 0.3 });
    expect(before.price).toBeCloseTo(6.854, 2);
    expect(after.price).toBeCloseTo(3.43, 2);
    expect(after.price).toBeLessThan(before.price / 1.9);
  });
});
