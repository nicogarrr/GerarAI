import { describe, expect, it } from 'vitest';
import {
  debtLeasesCloseDate,
  debtLeasesHasData,
  debtLeasesHeadline,
  debtLeasesParts,
  debtLeasesPeriodKind,
  debtLeasesReasonKey,
  type DebtLeasesResponse,
} from '@/lib/research/debt-leases';
import { TTM_PANEL_METRICS } from '@/lib/research/ttm-display';

const oficial = (over: Partial<DebtLeasesResponse> = {}): DebtLeasesResponse => ({
  ticker: 'NVDA',
  as_of: '2026-12-11',
  unit: 'USD',
  status: 'OFICIAL',
  date: '2025-01-26',
  parts: {
    total_debt: { value: 8500000000, fact_id: 1, source: 'SEC', source_url: 'https://www.sec.gov/x', reported_on: '2025-02-26' },
    cash_and_equivalents: { value: 1000000000, fact_id: 2, source: 'SEC', source_url: 'https://www.sec.gov/y', reported_on: '2025-02-26' },
    short_term_investments: { value: 61590000000, fact_id: 3, source: 'SEC', source_url: 'https://www.sec.gov/z', reported_on: '2025-02-26' },
  },
  net_debt_ex_operating_leases: -54090000000,
  operating_lease_liabilities: 1200000000,
  net_debt_with_operating_leases: -52890000000,
  operating_leases_may_be_partial: true,
  short_term_investments_included: true,
  reason: null,
  note: 'Deuda total menos caja e inversiones a corto.',
  ...over,
});

describe('debtLeasesHasData', () => {
  it('OFICIAL con cifra finita -> hay datos; SIN_DATOS, null o estado desconocido -> no', () => {
    expect(debtLeasesHasData(oficial())).toBe(true);
    expect(debtLeasesHasData(oficial({ status: 'SIN_DATOS', net_debt_ex_operating_leases: undefined, parts: {} }))).toBe(false);
    expect(debtLeasesHasData(null)).toBe(false);
    expect(debtLeasesHasData(undefined)).toBe(false);
    expect(debtLeasesHasData(oficial({ status: 'ok' }))).toBe(false);
  });
  it('OFICIAL sin clave net_debt_* (no la emite el backend) -> no hay datos, nunca cero', () => {
    const { net_debt_ex_operating_leases: _ex, net_debt_with_operating_leases: _with, ...rest } = oficial();
    expect(debtLeasesHasData(rest)).toBe(false);
    expect(debtLeasesHeadline(rest)).toBeNull();
  });
  it('cero es una cifra válida, no un ausente', () => {
    expect(debtLeasesHasData(oficial({ net_debt_ex_operating_leases: 0 }))).toBe(true);
    expect(debtLeasesHeadline(oficial({ net_debt_ex_operating_leases: 0 }))?.value).toBe(0);
  });
});

describe('debtLeasesHeadline', () => {
  it('la principal es la sin arrendamientos (la misma que imprime la tesis); la con arrendamientos va aparte', () => {
    expect(debtLeasesHeadline(oficial())).toEqual({ value: -54090000000, withLeases: -52890000000 });
  });
  it('sin arrendamientos declarados la secundaria es null, no cero', () => {
    const data = oficial({ operating_lease_liabilities: null, net_debt_with_operating_leases: null });
    expect(debtLeasesHeadline(data)).toEqual({ value: -54090000000, withLeases: null });
  });
});

describe('debtLeasesParts', () => {
  it('orden fijo deuda, caja, inversiones CP, arrendamientos aunque el objeto venga desordenado', () => {
    const data = oficial({
      parts: {
        operating_lease_liabilities: { value: 1200000000 },
        short_term_investments: { value: 61590000000 },
        cash_and_equivalents: { value: 1000000000 },
        total_debt: { value: 8500000000 },
      },
    });
    expect(debtLeasesParts(data).map((p) => p.key)).toEqual([
      'total_debt',
      'cash_and_equivalents',
      'short_term_investments',
      'operating_lease_liabilities',
    ]);
  });
  it('solo las partidas presentes; null o vacío -> ninguna', () => {
    expect(debtLeasesParts(oficial({ parts: { total_debt: { value: 5 } } })).map((p) => p.key)).toEqual(['total_debt']);
    expect(debtLeasesParts(oficial({ parts: {} }))).toEqual([]);
    expect(debtLeasesParts(oficial({ parts: null }))).toEqual([]);
    expect(debtLeasesParts(null)).toEqual([]);
  });
});

describe('debtLeasesCloseDate', () => {
  it('ES dd/mm/aaaa, EN aaaa-mm-dd; sin fecha o basura -> null', () => {
    expect(debtLeasesCloseDate(oficial(), 'es')).toBe('26/01/2025');
    expect(debtLeasesCloseDate(oficial(), 'en')).toBe('2025-01-26');
    expect(debtLeasesCloseDate(oficial({ date: null }), 'es')).toBeNull();
    expect(debtLeasesCloseDate(oficial({ date: 'ayer' }), 'es')).toBeNull();
    expect(debtLeasesCloseDate(null, 'es')).toBeNull();
  });
});

describe('debtLeasesReasonKey', () => {
  it('mapea los dos motivos del backend; desconocido -> null', () => {
    expect(debtLeasesReasonKey('sin_deuda_total')).toBe('research.debtLeases.reasonNoTotalDebt');
    expect(debtLeasesReasonKey('sin_caja_del_mismo_cierre')).toBe('research.debtLeases.reasonNoCashSameClose');
    expect(debtLeasesReasonKey(null)).toBeNull();
    expect(debtLeasesReasonKey('otro')).toBeNull();
  });
});

describe('una sola cifra de deuda neta en la ficha', () => {
  it('el TTM ya no repite la deuda neta: la única cifra vive en DebtLeasesPanel', () => {
    expect(TTM_PANEL_METRICS).not.toContain('net_debt');
  });
});

describe('debtLeasesPeriodKind', () => {
  it('declara FY/Q1-Q4 del backend; ausente o basura -> null', () => {
    expect(debtLeasesPeriodKind(oficial({ period_kind: 'Q3' }))).toBe('Q3');
    expect(debtLeasesPeriodKind(oficial({ period_kind: 'fy' }))).toBe('FY');
    expect(debtLeasesPeriodKind(oficial({ period_kind: null }))).toBeNull();
    expect(debtLeasesPeriodKind(oficial({ period_kind: 'H1' }))).toBeNull();
    expect(debtLeasesPeriodKind(null)).toBeNull();
  });
});
