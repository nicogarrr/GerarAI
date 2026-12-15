/** Read-time quarantine. The persisted fact is preserved for source repair. */
const AUDIT_EN: Record<string, string> = {
  'Capitalización pendiente de auditoría: unidad monetaria no verificada': 'Market cap pending audit: currency unit not verified',
  'BPA pendiente de auditoría: unidad no verificada': 'EPS pending audit: unit not verified',
  'BPA pendiente de auditoría: valor sin linaje de filing verificable': 'EPS pending audit: value without a verifiable filing lineage',
};

/** Motivo de cuarentena en el idioma elegido (español por defecto). */
export function factDisplayAudit(ticker: string, fact: {
  metric: string; unit: string; period: string; value: string;
}, locale: 'es' | 'en' = 'es'): string | null {
  const reason = factDisplayAuditEs(ticker, fact);
  return reason && locale === 'en' ? AUDIT_EN[reason] ?? reason : reason;
}

function factDisplayAuditEs(_ticker: string, fact: {
  metric: string; unit: string; period: string; value: string;
}): string | null {
  if (fact.metric === 'market_cap' && !/^[A-Z]{3}$/.test(fact.unit)) {
    return 'Capitalización pendiente de auditoría: unidad monetaria no verificada';
  }
  if (fact.metric !== 'eps_diluted' && fact.metric !== 'eps') return null;
  // EPS is currency per share. A currency total or a share count is not EPS.
  if (!/^[A-Z]{3}\/(?:share|shares)$/.test(fact.unit)) {
    return 'BPA pendiente de auditoría: unidad no verificada';
  }
  // Regla general (antes un caso concreto por ticker, generalizado el
  // 15-dic-2026): un BPA de más de un millón de divisa por acción no es
  // un BPA, es un total o un recuento con la unidad cambiada, en
  // cualquier empresa. No se divide por millones ni se sustituye por
  // un BPA inferido.
  if (Math.abs(Number(fact.value)) > 1_000_000) {
    return 'BPA pendiente de auditoría: valor sin linaje de filing verificable';
  }
  return null;
}

export type FactLike = {
  metric: string; unit: string; period: string; value: string;
  fiscal_year?: number | null;
};

function num(fact: FactLike | undefined): number | null {
  if (!fact) return null;
  const value = Number(fact.value);
  return Number.isFinite(value) ? value : null;
}

/**
 * BPA fósil (auditoría 15-dic-2026): un último BPA implicaba un
 * recuento de acciones (beneficio del periodo / BPA) frente a un
 * recuento actual muy superior, porque el hecho venía de antes de la
 * dilución/SPAC y se leía como BPA actual. Solo se cuarentena el BPA
 * más reciente —el histórico con su recuento de entonces es legítimo—
 * y solo con unidades absolutas comparables (beneficio en divisa,
 * BPA en divisa/acción de la misma divisa); sin eso, no se infiere.
 */
export function factCrossAudit(
  fact: FactLike,
  facts: FactLike[],
  locale: 'es' | 'en' = 'es',
): string | null {
  if (fact.metric !== 'eps_diluted' && fact.metric !== 'eps') return null;
  const epsFacts = facts.filter((f) => f.metric === 'eps_diluted' || f.metric === 'eps');
  const latestPeriod = epsFacts.reduce((acc, f) => (f.period > acc ? f.period : acc), '');
  if (fact.period !== latestPeriod) return null;
  const eps = num(fact);
  const incomeFact = facts.find((f) => f.metric === 'net_income' && f.period === fact.period);
  const income = num(incomeFact);
  if (!eps || !income || !incomeFact) return null;
  const currency = fact.unit.split('/')[0];
  if (!/^[A-Z]{3}$/.test(currency) || incomeFact.unit !== currency) return null;
  const impliedShares = Math.abs(income / eps);
  const shareFacts = facts.filter(
    (f) => (f.metric === 'shares_diluted' || f.metric === 'shares_outstanding') && num(f),
  );
  if (!shareFacts.length || !impliedShares) return null;
  const latestSharesFact = shareFacts.reduce((acc, f) =>
    (f.fiscal_year ?? 0) > (acc.fiscal_year ?? 0) ||
    ((f.fiscal_year ?? 0) === (acc.fiscal_year ?? 0) && f.period > acc.period) ? f : acc);
  const latestShares = Math.abs(num(latestSharesFact) ?? 0);
  if (!latestShares) return null;
  const ratio = impliedShares / latestShares;
  if (ratio >= 0.25 && ratio <= 4) return null;
  return locale === 'en'
    ? 'EPS pending audit: implied share count is far from the latest reported count'
    : 'BPA pendiente de auditoría: las acciones que implica quedan muy lejos del último recuento reportado';
}

/**
 * Identidad de balance (auditoría 15-dic-2026): activo
 * frente a pasivo + patrimonio del mismo periodo y unidad. Si no
 * cuadra más allá del redondeo (2 % del activo), la cifra se muestra
 * con aviso; no se corrige ni se esconde un hecho del filing.
 */
export function factBalanceNotice(
  fact: FactLike,
  facts: FactLike[],
  locale: 'es' | 'en' = 'es',
): string | null {
  if (fact.metric !== 'total_assets') return null;
  const assets = num(fact);
  const liabilities = facts.find(
    (f) => f.metric === 'total_liabilities' && f.period === fact.period && f.unit === fact.unit);
  const equity = facts.find(
    (f) => f.metric === 'total_equity' && f.period === fact.period && f.unit === fact.unit);
  const liabValue = num(liabilities);
  const equityValue = num(equity);
  if (!assets || liabValue === null || equityValue === null) return null;
  const gap = Math.abs(assets - (liabValue + equityValue));
  if (gap <= Math.abs(assets) * 0.02) return null;
  const pct = Math.round((gap / Math.abs(assets)) * 100);
  return locale === 'en'
    ? `Balance does not balance this period: assets differ from liabilities + equity by ${pct}%`
    : `El balance no cuadra en este periodo: el activo difiere del pasivo + patrimonio en un ${pct} %`;
}

/** Métricas de «foto» de balance: su último dato disponible se lee como
 *  estado actual. JPM tenia efectivo de 2018 y deuda total de 2013 frente
 *  a ingresos de 2025: el numero es historia, no el estado de hoy. */
const BALANCE_SNAPSHOT_METRICS = new Set([
  'cash_and_equivalents',
  'total_debt',
  'net_debt',
  'total_assets',
  'total_equity',
  'working_capital',
]);

/** Aviso cuando el último hecho de una métrica de balance va muy por detrás
 *  del último dato de la empresa. Tolerancia de un ejercicio (calendarios
 *  fiscales distintos); más allá, el número se muestra con aviso para que
 *  nadie lo tome por el estado actual. Las filas históricas (no las últimas)
 *  no llevan aviso: su antigüedad es evidente. */
export function factStalenessNotice(
  fact: { metric: string; fiscal_year: number | null },
  context: { isLatestForMetric: boolean; latestFiscalYear: number | null; currentYear?: number },
  locale: 'es' | 'en' = 'es',
): string | null {
  if (!context.isLatestForMetric || context.latestFiscalYear === null) return null;
  if (!BALANCE_SNAPSHOT_METRICS.has(fact.metric) || fact.fiscal_year === null) return null;
  const behindCompany = context.latestFiscalYear - fact.fiscal_year > 1;
  // Ficha entera vieja: aunque el dato sea el más reciente de la empresa, si
  // va más de un ejercicio por detrás del año en curso tampoco es el estado
  // actual (efectivo de 2018 con latestFiscalYear=2018 antes no avisaba).
  // La cifra se muestra igualmente: el aviso informa, no esconde.
  const currentYear = context.currentYear ?? new Date().getFullYear();
  const sheetStale = currentYear - fact.fiscal_year > 1;
  if (!behindCompany && !sheetStale) return null;
  return locale === 'en'
    ? `Latest available figure: ${fact.fiscal_year}, not refreshed since`
    : `Último dato disponible: ${fact.fiscal_year}, sin refresco posterior`;
}
