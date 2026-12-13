import { describe, expect, it } from 'vitest';
import {
  auditClaimEvidence,
  dailyDecisionDigest,
  evaluateAiHistory,
  horizonOf,
  traceClaim,
  traceEvidence,
  type AiPredictionRecord,
  type AuditableEvidence,
  type DecisionChange,
} from '@/lib/research/evidence-audit';

const ev = (partial: Partial<AuditableEvidence>): AuditableEvidence => ({
  id: 1,
  evidence_type: 'supports',
  confidence: 0.8,
  source_tier: 'secondary',
  quote: 'cita literal',
  created_at: '2026-12-13T10:00:00Z',
  ...partial,
});

describe('auditClaimEvidence (análisis contradictorio)', () => {
  it('sin evidencia: no se afirma nada', () => {
    expect(auditClaimEvidence([]).verdict).toBe('sin_evidencia');
  });

  it('respaldo sin contra: corroborada', () => {
    const audit = auditClaimEvidence([ev({ id: 1 }), ev({ id: 2, source_tier: 'official' })]);
    expect(audit.verdict).toBe('corroborada');
    expect(audit.counts.supports).toBe(2);
  });

  it('contradicción oficial con peso >= respaldo: contradicha, aunque haya más piezas a favor', () => {
    const audit = auditClaimEvidence([
      ev({ id: 1 }), ev({ id: 2 }), ev({ id: 3 }),
      ev({ id: 4, evidence_type: 'contradicts', source_tier: 'official', confidence: 1 }),
    ]);
    // 3 × (0,5 × 0,8) = 1,2 a favor frente a 1,0 en contra: contestada, no corroborada.
    expect(audit.verdict).toBe('contestada');
    expect(audit.hasOfficialContradiction).toBe(true);
    expect(audit.strongestAgainst?.id).toBe(4);
  });

  it('contra que supera al respaldo: contradicha', () => {
    const audit = auditClaimEvidence([
      ev({ id: 1, confidence: 0.5 }),
      ev({ id: 2, evidence_type: 'contradicts', source_tier: 'official', confidence: 0.9 }),
    ]);
    expect(audit.verdict).toBe('contradicha');
  });

  it('contra menor no oficial no tumba, pero queda contada', () => {
    const audit = auditClaimEvidence([
      ev({ id: 1, source_tier: 'official', confidence: 1 }),
      ev({ id: 2, source_tier: 'official', confidence: 1 }),
      ev({ id: 3, evidence_type: 'contradicts', source_tier: 'social', confidence: 0.5 }),
    ]);
    expect(audit.verdict).toBe('corroborada');
    expect(audit.counts.contradicts).toBe(1);
    expect(audit.strongestAgainst?.id).toBe(3);
  });

  it('solo contexto/incierta: incierta, nunca corroborada', () => {
    const audit = auditClaimEvidence([ev({ evidence_type: 'context' }), ev({ id: 2, evidence_type: 'uncertain' })]);
    expect(audit.verdict).toBe('incierta');
  });

  it('pieza decisiva sin cita literal se señala', () => {
    const audit = auditClaimEvidence([ev({ quote: null })]);
    expect(audit.decisiveWithoutQuote).toBe(true);
  });

  it('confianza string del backend y valores fuera de rango se acotan', () => {
    const audit = auditClaimEvidence([ev({ confidence: '0.8000' }), ev({ id: 2, confidence: 7 })]);
    expect(audit.supportWeight).toBeCloseTo(0.4 + 0.5, 3);
  });
});

describe('trazabilidad por afirmación', () => {
  it('pieza completa: documento/fecha/periodo/divisa/fuente/cita', () => {
    const trace = traceEvidence({
      ...ev({}),
      document_id: 42,
      document_published_at: '2026-11-05T00:00:00Z',
      period: '2026-Q3',
      currency: 'EUR',
      source_url: 'https://example.com/filing',
    });
    expect(trace.complete).toBe(true);
    expect(trace.missing).toEqual([]);
  });

  it('fail-closed: la fecha de registro NO sustituye a la del documento y periodo/divisa no se infieren', () => {
    const trace = traceEvidence({ ...ev({ quote: 'ingresos de 1.000 M€ en el tercer trimestre' }), document_id: 7, source_url: 'https://example.com/x' });
    expect(trace.missing).toContain('fecha_documento');
    expect(trace.missing).toContain('periodo');
    expect(trace.missing).toContain('divisa');
    expect(trace.complete).toBe(false);
  });

  it('divisa no ISO y fuente no http no cuentan como trazables', () => {
    const trace = traceEvidence({ ...ev({}), currency: 'euros', source_url: 'javascript:alert(1)' });
    expect(trace.missing).toContain('divisa');
    expect(trace.missing).toContain('fuente');
  });

  it('traceClaim declara los campos que faltan en todas las piezas', () => {
    const claim = traceClaim([
      { ...ev({ id: 1 }), document_id: 1, period: 'FY2025' },
      { ...ev({ id: 2 }), document_id: 2, currency: 'USD' },
    ]);
    expect(claim.missingEverywhere).toEqual(['fecha_documento', 'fuente']);
    expect(claim.hasCompletePiece).toBe(false);
    expect(traceClaim([]).missingEverywhere).toHaveLength(6);
  });
});

describe('evaluación histórica IA por horizonte', () => {
  const rec = (partial: Partial<AiPredictionRecord>): AiPredictionRecord => ({
    id: 'x', ticker: 'ASTS', horizonDays: 90, probability: 0.8, outcome: true, ...partial,
  });

  it('horizontes: intradía/corto/medio/largo', () => {
    expect(horizonOf(0.5)).toBe('intradia');
    expect(horizonOf(30)).toBe('corto');
    expect(horizonOf(180)).toBe('medio');
    expect(horizonOf(365)).toBe('largo');
  });

  it('muestra insuficiente: enseña n y errores, no inventa tasa ni calibración', () => {
    const [medio] = evaluateAiHistory([rec({}), rec({ id: 'y', outcome: false })])
      .filter((h) => h.horizon === 'medio');
    expect(medio.matured).toBe(2);
    expect(medio.hits).toBe(1);
    expect(medio.misses).toBe(1);
    expect(medio.hitRate).toBeNull();
    expect(medio.brier).toBeNull();
    expect(medio.sampleSufficient).toBe(false);
    expect(medio.worstMisses.map((r) => r.id)).toEqual(['y']);
  });

  it('pendientes no cuentan como acierto ni error', () => {
    const [largo] = evaluateAiHistory([rec({ horizonDays: 400, outcome: null })])
      .filter((h) => h.horizon === 'largo');
    expect(largo.pending).toBe(1);
    expect(largo.matured).toBe(0);
  });

  it('con muestra suficiente: tasa, Brier y calibración coherentes', () => {
    // 20 predicciones al 80 % con 16 aciertos: calibración casi perfecta.
    const records = Array.from({ length: 20 }, (_, i) =>
      rec({ id: String(i), outcome: i < 16, magnitudeError: 0.1 }));
    const [medio] = evaluateAiHistory(records).filter((h) => h.horizon === 'medio');
    expect(medio.hitRate).toBe(0.8);
    expect(medio.brier).toBeCloseTo((16 * 0.04 + 4 * 0.64) / 20, 3);
    expect(medio.calibrationError).toBe(0);
    expect(medio.medianMagnitudeError).toBe(0.1);
  });

  it('sobreconfianza se detecta: 90 % declarado, 50 % real', () => {
    const records = Array.from({ length: 20 }, (_, i) =>
      rec({ id: String(i), probability: 0.9, outcome: i < 10 }));
    const [medio] = evaluateAiHistory(records).filter((h) => h.horizon === 'medio');
    expect(medio.calibrationError).toBeCloseTo(0.4, 3);
    expect(medio.worstMisses).toHaveLength(5);
  });
});

describe('resumen diario: solo cambios de decisión', () => {
  const change = (partial: Partial<DecisionChange>): DecisionChange => ({
    id: '1', ticker: 'ASTS', kind: 'contradiccion_oficial', materiality: 8,
    evidenceKey: 'doc-1', createdAt: '2026-12-13T08:00:00Z', headline: 'x', ...partial,
  });

  it('sin cambios decisivos: silencio', () => {
    const digest = dailyDecisionDigest(
      [change({ kind: 'noticia_sin_impacto' }), change({ id: '2', kind: 'precio_sin_cruce', evidenceKey: 'doc-2' })],
      ['ASTS'],
    );
    expect(digest.silent).toBe(true);
    expect(digest.items).toEqual([]);
    expect(digest.dropped).toBe(2);
  });

  it('solo tu universo, materialidad mínima y una vez por evidencia', () => {
    const digest = dailyDecisionDigest(
      [
        change({ id: 'a' }),
        change({ id: 'b', headline: 'duplicado misma evidencia' }),
        change({ id: 'c', ticker: 'NVDA', evidenceKey: 'doc-3' }),
        change({ id: 'd', materiality: 3, evidenceKey: 'doc-4' }),
        change({ id: 'e', kind: 'tesis_invalidada', materiality: 10, evidenceKey: 'doc-5' }),
      ],
      ['asts'],
    );
    expect(digest.items.map((i) => i.id)).toEqual(['e', 'a']);
    expect(digest.silent).toBe(false);
    expect(digest.dropped).toBe(3);
  });
});
