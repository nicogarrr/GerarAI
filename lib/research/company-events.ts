// @ts-expect-error TS5097: node --experimental-strip-types necesita la extensión.
import { participationSource } from './schedule13dg.ts';

/** Forma de GET /api/companies/{t}/events (company_events.py). Solo lo que la ficha pinta. */
export type CompanyNextEvent = {
  date: string | null; hour: string | null; quarter: number | null; year: number | null;
  eps_estimate: number | null; revenue_estimate: number | null; source: string;
};
export type CompanyEventHistory = {
  period: string; quarter: number | null; year: number | null;
  release_date?: string | null; fiscal_period?: string | null;
  eps_estimate: number | null; eps_actual: number | null;
  revenue_estimate: number | null; revenue_actual: number | null;
  eps_surprise_percent: number | null; source: string;
};
export type CompanyEventsData = {
  ticker: string; as_of: string; calendar_status: string; eps_history_status: string;
  next_event: CompanyNextEvent | null; history: CompanyEventHistory[]; source: string; note: string | null;
};
/** Forma de GET /api/companies/{t}/filings. */
export type CompanyFilingItem = { form: string; filed_at: string | null; period: string | null; items?: string | null; accession: string; url: string; source: string };
export type CompanyFilingsData = {
  ticker: string; as_of: string; sec_status: string; filings: CompanyFilingItem[]; source: string | null; note: string | null;
};
/** Forma de GET /api/companies/{t}/results-materials (notas y presentaciones leídas de EDGAR). */
export type ResultsMaterialDoc = { kind: string; label: string; exhibit: string; url: string };
export type ResultsMaterialItem = {
  status: string; filed_at: string | null; filing_url: string | null; accession: string | null; form: string | null;
  period_label: string | null; partial?: boolean; documents: ResultsMaterialDoc[];
};
export type CompanyResultsMaterials = { ticker: string; as_of: string; status: string; items: ResultsMaterialItem[]; source: string };

/** Un split registrado (`CorporateAction`) de GET /api/companies/{t}/splits. */
export type CompanySplitEvent = {
  id: number;
  action_type: string;
  effective_date: string | null;
  ratio: number | null;
  description: string;
  applied: boolean;
  source: string;
};

/** Forma de GET /api/companies/{t}/splits: sin filas, events vacío (nunca un split inventado). */
export type CompanySplitsData = {
  ticker: string;
  as_of: string;
  count: number;
  events: CompanySplitEvent[];
  source: string;
};

/**
 * Ratio legible de un split: `10:1` (split) o `1:10` (reverse de 0,1). Sin ratio
 * válido, null (el panel pinta N/D, nunca un ratio supuesto).
 */
export function splitRatioLabel(ratio: number | null, actionType: string): string | null {
  if (typeof ratio !== 'number' || !Number.isFinite(ratio) || ratio <= 0) return null;
  if (actionType === 'reverse_split') {
    const inv = 1 / ratio;
    return Number.isInteger(inv) ? `1:${inv}` : `1:${inv.toFixed(2)}`;
  }
  return Number.isInteger(ratio) ? `${ratio}:1` : `${ratio}:1`;
}

export type CompanyEventsHub = { events: CompanyEventsData | null; filings: CompanyFilingsData | null; materials: CompanyResultsMaterials | null; splits: CompanySplitsData | null };

/** Tipo de anexo que sabe pintar la ficha; cualquier otro valor del motor cae en documento genérico. */
export const materialKind = (kind: string): 'nota_prensa' | 'presentacion' | 'documento' =>
  kind === 'nota_prensa' || kind === 'presentacion' ? kind : 'documento';

/** Formularios que cuentan como evento de la empresa en la ficha (el resto del índice sigue en Documentos). */
export const EVENT_FORMS = ['8-K', '8-K/A', '6-K', 'DEF 14A', '10-K', '10-K/A', '10-Q', '10-Q/A', '20-F'] as const;
export const EVENT_FILINGS_SHOWN = 12;

/** Solo enlaces a sec.gov/Archives (la misma regla que 13D/G); cualquier otra URL se pinta sin enlace. */
export const eventFilingUrl = (url: string | null | undefined): string | null => participationSource(url ?? null);

/** Filings que la ficha muestra: formularios de evento, más recientes primero; los sin fecha, al final. */
export function eventFilings(data: CompanyFilingsData | null): CompanyFilingItem[] {
  if (!data) return [];
  const allowed = new Set<string>(EVENT_FORMS);
  return data.filings
    .filter((f) => allowed.has(String(f.form).toUpperCase()))
    .sort((a, b) => (b.filed_at ?? '').localeCompare(a.filed_at ?? ''))
    .slice(0, EVENT_FILINGS_SHOWN);
}

/** Franja que publica la fuente: solo bmo/amc se traducen; cualquier otra marca no se inventa. */
export const knownHour = (hour: string | null): 'bmo' | 'amc' | null => {
  const h = (hour ?? '').toLowerCase();
  return h === 'bmo' || h === 'amc' ? h : null;
};

/** Items del 8-K que EDGAR declara ("2.02,9.01"); token exacto, nunca por subcadena (15.07 no es 5.07). */
export const filingItems = (filing: CompanyFilingItem): string[] =>
  typeof filing.items === 'string' ? filing.items.split(',').map((x) => x.trim()).filter(Boolean) : [];

export const MEETING_SHOWN = 6;

/** Qué es el filing para la ficha: solo lo que el propio formulario o sus Items declaran; el resto no se etiqueta. */
export type FilingLabel = 'proxy' | 'vote' | 'results';
export function filingLabel(filing: CompanyFilingItem): FilingLabel | null {
  const form = String(filing.form).toUpperCase();
  if (form === 'DEF 14A') return 'proxy';
  if (form === '8-K' || form === '8-K/A') {
    const items = filingItems(filing);
    if (items.includes('5.07')) return 'vote';
    if (items.includes('2.02')) return 'results';
  }
  return null;
}

/** Juntas de accionistas en el índice leído: DEF 14A (proxy) y 8-K Item 5.07 (resultado de votaciones). Más recientes primero. */
export function meetingFilings(data: CompanyFilingsData | null): CompanyFilingItem[] {
  if (!data) return [];
  return data.filings
    .filter((f) => { const l = filingLabel(f); return l === 'proxy' || l === 'vote'; })
    .sort((a, b) => (b.filed_at ?? '').localeCompare(a.filed_at ?? ''))
    .slice(0, MEETING_SHOWN);
}
