import { describe, expect, it } from 'vitest';

import {
  MIN_SESSIONS_FOR_RISK_STATS,
  hasEnoughRiskHistoryForTearsheet,
  riskHistoryProgress,
} from '@/lib/portfolio/risk-history';

/**
 * Auditoría 7, hallazgo 6: Sharpe y caída máxima exigen 30 observaciones
 * de retorno Y 30 sesiones de instantáneas. La puerta vieja solo miraba
 * los retornos, así que una serie cualificada con pocos snapshots visibles
 * podía mostrar una «Caída máxima 100,00 %» con 2 sesiones.
 */
describe('hasEnoughRiskHistoryForTearsheet (auditoría 7, hallazgo 6)', () => {
  it('exige 30 y 30', () => {
    expect(hasEnoughRiskHistoryForTearsheet(30, 30)).toBe(true);
    expect(hasEnoughRiskHistoryForTearsheet(120, 45)).toBe(true);
    expect(hasEnoughRiskHistoryForTearsheet(30, 29)).toBe(false);
    expect(hasEnoughRiskHistoryForTearsheet(29, 30)).toBe(false);
    // El caso auditado: retornos suficientes pero solo 2 sesiones.
    expect(hasEnoughRiskHistoryForTearsheet(45, 2)).toBe(false);
    expect(hasEnoughRiskHistoryForTearsheet(2, 2)).toBe(false);
    expect(hasEnoughRiskHistoryForTearsheet(null, 30)).toBe(false);
    expect(hasEnoughRiskHistoryForTearsheet(30, null)).toBe(false);
    expect(hasEnoughRiskHistoryForTearsheet(30, undefined)).toBe(false);
  });

  it('el mínimo sigue siendo 30', () => {
    expect(MIN_SESSIONS_FOR_RISK_STATS).toBe(30);
  });
});

describe('riskHistoryProgress', () => {
  it('manda el conteo menor: 30 valoraciones y 2 observaciones no es 30/30', () => {
    expect(riskHistoryProgress(2, 30)).toBe(2);
    expect(riskHistoryProgress(30, 2)).toBe(2);
    expect(riskHistoryProgress(45, 40)).toBe(30);
    expect(riskHistoryProgress(null, 30)).toBeNull();
    expect(riskHistoryProgress(2, null)).toBeNull();
  });
});
