import { describe, expect, it } from 'vitest';
import {
  ALERT_SEVERITIES,
  DEFAULT_ALERT_SEVERITY,
  normalizeAlertSeverity,
} from '@/lib/alerts/severity';

// Coherencia formulario -> regla -> bandeja: el defecto es «medium»
// en todas las superficies y solo la escala elegible se conserva;
// cualquier otro valor guardado/elegido cae al defecto, nunca a
// crítica/alta por accidente.
describe('severidad de regla de alerta', () => {
  it('defecto medio, sin nacer crítica ni alta', () => {
    expect(DEFAULT_ALERT_SEVERITY).toBe('medium');
    expect(normalizeAlertSeverity(undefined)).toBe('medium');
    expect(normalizeAlertSeverity(null)).toBe('medium');
  });

  it('conserva la severidad elegida de la escala', () => {
    for (const severity of ALERT_SEVERITIES) {
      expect(normalizeAlertSeverity(severity)).toBe(severity);
    }
    expect(ALERT_SEVERITIES).toEqual(['critical', 'high', 'medium', 'low']);
  });

  it('valores fuera de escala no se inflan', () => {
    expect(normalizeAlertSeverity('info')).toBe('medium');
    expect(normalizeAlertSeverity('CRITICAL')).toBe('medium');
    expect(normalizeAlertSeverity(3)).toBe('medium');
  });
});
