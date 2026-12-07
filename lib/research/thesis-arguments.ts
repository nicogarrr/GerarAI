/** Argumentos bull/bear de la tesis con estado, prueba medible y próxima revisión. */
export type ArgumentSide = 'bull' | 'bear';
export type ArgumentStatus = 'holding' | 'weakening' | 'faded' | 'no_evaluable';
export type ArgumentReview = 'vencida' | 'al_dia' | 'sin_fecha';

export const ARGUMENT_STATUSES: ArgumentStatus[] = ['holding', 'weakening', 'faded', 'no_evaluable'];

export interface ThesisArgument {
  id: number;
  side: ArgumentSide;
  argument: string;
  test_metric: string | null;
  status: ArgumentStatus;
  source_url: string | null;
  source_date: string | null;
  what_to_watch: string | null;
  next_check_date: string | null;
  review: ArgumentReview;
}

export interface ThesisArgumentInput {
  side: ArgumentSide;
  argument: string;
  test_metric?: string | null;
  status: ArgumentStatus;
  source_url?: string | null;
  source_date?: string | null;
  what_to_watch?: string | null;
  next_check_date?: string | null;
}

const isStatus = (v: unknown): v is ArgumentStatus => ARGUMENT_STATUSES.includes(v as ArgumentStatus);
const text = (v: unknown): string | null => (typeof v === 'string' && v.trim() ? v : null);

/** Solo enlaces https (new URL ya rechaza «https://» sin host): un javascript: o http: del backend nunca llega a un href. */
export function safeHttpsUrl(value: unknown): string | null {
  if (typeof value !== 'string') return null;
  try {
    const url = new URL(value);
    return url.protocol === 'https:' ? value : null;
  } catch {
    return null;
  }
}

/** Normaliza la respuesta del backend; descarta filas mal formadas en vez de pintarlas a medias. */
export function coerceArguments(raw: unknown): ThesisArgument[] {
  if (!Array.isArray(raw)) return [];
  const out: ThesisArgument[] = [];
  for (const row of raw) {
    const r = (row ?? {}) as Record<string, unknown>;
    const argument = text(r.argument);
    if (typeof r.id !== 'number' || (r.side !== 'bull' && r.side !== 'bear') || !argument) continue;
    out.push({
      id: r.id,
      side: r.side,
      argument,
      test_metric: text(r.test_metric),
      status: isStatus(r.status) ? r.status : 'no_evaluable',
      source_url: safeHttpsUrl(r.source_url),
      source_date: text(r.source_date),
      what_to_watch: text(r.what_to_watch),
      next_check_date: text(r.next_check_date),
      review: r.review === 'vencida' || r.review === 'al_dia' ? r.review : 'sin_fecha',
    });
  }
  return out;
}

/** Trozos vacíos a null para que el backend no reciba cadenas en blanco. */
export function toInput(form: {
  side: ArgumentSide;
  argument: string;
  test_metric: string;
  status: ArgumentStatus;
  source_url: string;
  source_date: string;
  what_to_watch: string;
  next_check_date: string;
}): ThesisArgumentInput {
  const n = (v: string) => v.trim() || null;
  return {
    side: form.side,
    argument: form.argument.trim(),
    test_metric: n(form.test_metric),
    status: form.status,
    source_url: n(form.source_url),
    source_date: n(form.source_date),
    what_to_watch: n(form.what_to_watch),
    next_check_date: n(form.next_check_date),
  };
}
