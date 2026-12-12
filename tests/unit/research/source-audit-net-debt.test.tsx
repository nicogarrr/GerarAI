import { describe, expect, it } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import { netDebtMismatch, SourceAuditDetail } from '@/components/research/SourceAuditDetail';
import type { ResearchSourceAudit } from '@/lib/actions/research.actions';

// A13 H-1: la conciliación de deuda neta no puede depender de que la tesis
// cite exactamente el mismo cierre que la cifra OFICIAL. El caso que la
// motivó (−54,09 de la tesis frente a −2,14 OFICIAL) convive en silencio
// en cuanto la tesis cita otro cierre.
const OLD_CLAIM = 'NVDA: deuda neta de −54,09 mil M USD (2025-01-26:FY)';
const SAME_CLAIM = 'NVDA: deuda neta de −54,09 mil M USD (2026-01-25:FY)';
const NEWER_CLAIM = 'NVDA: deuda neta de −54,09 mil M USD (2027-01-25:FY)';
// La canónica real llega en unidades crudas (debt-leases: unit ISO, valor
// sin escalar); la afirmación va escalada («mil M»). El fixture anterior
// (-2.14 'mil M USD') no existe en la API y tapaba el descuadre de escala.
const CANONICAL = { value: -2_140_000_000, unit: 'USD', date: '2026-01-25' };

function auditWith(claims: string[]): ResearchSourceAudit {
  return {
    id: 1, passed: false, source_coverage_score: 100, thesis_version: 3, created_at: '2026-10-30T10:00:00Z',
    required_fixes: [], unsupported_claims: claims, data_conflicts: [], weak_claims: [],
  } as unknown as ResearchSourceAudit;
}

describe('netDebtMismatch entre cierres (A13 H-1)', () => {
  it('mismo cierre y cifras distintas: aviso de descuadre', () => {
    const mismatch = netDebtMismatch(SAME_CLAIM, CANONICAL);
    expect(mismatch?.kind).toBe('same-close');
    expect(mismatch?.claimValue).toBe(-54_090_000_000);
    expect(mismatch?.canonicalValue).toBe(-2_140_000_000);
    expect(mismatch?.claimDate).toBe('2026-01-25');
    expect(mismatch?.canonicalDate).toBe('2026-01-25');
  });

  it('mismo cierre y cifras que coinciden: sin aviso', () => {
    expect(netDebtMismatch('NVDA: deuda neta de −2,14 mil M USD (2026-01-25:FY)', CANONICAL)).toBeNull();
  });

  it('afirmación de un cierre ANTERIOR a la canónica: se suprime (la canónica posterior con fecha está en Finanzas)', () => {
    expect(netDebtMismatch(OLD_CLAIM, CANONICAL)).toBeNull();
  });

  it('afirmación de un cierre POSTERIOR a la canónica: aviso de otro cierre con las dos fechas', () => {
    const mismatch = netDebtMismatch(NEWER_CLAIM, CANONICAL);
    expect(mismatch?.kind).toBe('other-close');
    expect(mismatch?.claimDate).toBe('2027-01-25');
    expect(mismatch?.canonicalDate).toBe('2026-01-25');
  });

  it('cifras que coinciden aunque el cierre difiera: sin aviso', () => {
    expect(netDebtMismatch('NVDA: deuda neta de −2,14 mil M USD (2027-01-25:FY)', CANONICAL)).toBeNull();
  });

  it('escala M y redondeo de la afirmación: coincide si la canónica redondea a la cifra redactada', () => {
    expect(netDebtMismatch('NVDA: deuda neta de −2.140,00 M USD (2026-01-25:FY)', CANONICAL)).toBeNull();
    expect(netDebtMismatch('NVDA: deuda neta de −2,14 mil M USD (2026-01-25:FY)', { ...CANONICAL, value: -2_136_000_000 })).toBeNull();
    expect(netDebtMismatch('NVDA: deuda neta de −2,14 mil M USD (2026-01-25:FY)', { ...CANONICAL, value: -2_100_000_000 })?.kind).toBe('same-close');
  });

  it('divisa distinta o escala no reconocida: no se compara', () => {
    expect(netDebtMismatch('NVDA: deuda neta de −54,09 mil M EUR (2026-01-25:FY)', CANONICAL)).toBeNull();
    expect(netDebtMismatch('NVDA: deuda neta de −54,09 miles USD (2026-01-25:FY)', CANONICAL)).toBeNull();
  });

  it('sin canónica, sin fecha canónica o afirmación sin formato: sin aviso', () => {
    expect(netDebtMismatch(SAME_CLAIM, null)).toBeNull();
    expect(netDebtMismatch(SAME_CLAIM, { ...CANONICAL, date: null })).toBeNull();
    expect(netDebtMismatch('NVDA: deuda neta de −54,09 mil M USD', CANONICAL)).toBeNull();
  });

  it('el detalle pinta el aviso de otro cierre con ambas fechas, en español y en inglés', () => {
    const es = renderToStaticMarkup(
      <SourceAuditDetail audit={auditWith([NEWER_CLAIM])} ticker="NVDA" canonicalNetDebt={CANONICAL} />,
    );
    expect(es).toContain('otro cierre');
    expect(es).toContain('25 ene 2027');
    expect(es).toContain('25 ene 2026');
    expect(es).toContain('−54,09');
    expect(es).toContain('2,14 mil M');
    expect(es).not.toContain('2.140.000.000');
    const en = renderToStaticMarkup(
      <SourceAuditDetail audit={auditWith([NEWER_CLAIM])} ticker="NVDA" locale="en" canonicalNetDebt={CANONICAL} />,
    );
    expect(en).toContain('different close');
    expect(en).toContain('Jan 25, 2027');
    expect(en).toContain('Jan 25, 2026');
  });

  it('el detalle no pinta aviso para la afirmación de un cierre anterior', () => {
    const html = renderToStaticMarkup(
      <SourceAuditDetail audit={auditWith([OLD_CLAIM])} ticker="NVDA" canonicalNetDebt={CANONICAL} />,
    );
    expect(html).not.toContain('otro cierre');
    expect(html).not.toContain('no concuerda');
  });
});
