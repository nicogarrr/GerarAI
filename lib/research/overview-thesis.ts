/**
 * La tarjeta «Última tesis» del Resumen y la sección Tesis leían dos
 * fuentes distintas: el snapshot de la empresa (`latest_thesis`) y el
 * workspace de tesis (`GET /api/thesis/{ticker}/latest`). En vivo
 * divergen: el Resumen anunciaba «v36 · borrador» mientras la sección
 * Tesis decía «Aún no existe ninguna tesis. 0 versiones · 0 afirmaciones»
 * (A12 vivo, NVDA/AAPL/ASTS, 11-dic-2026). El workspace es la fuente que
 * alimenta la sección Tesis, así que es la que decide si hay tesis y
 * cuál es la vigente; el snapshot solo se conserva cuando coinciden
 * id, versión, estado y ámbito, porque trae la valoración de decisión (`decision_valuation`)
 * que el workspace no devuelve.
 *
 * Tres estados, sin fingir: 'ok' (hay tesis verificada), 'none' (el
 * workspace dice que no hay) y 'unknown' (la lectura falló: no se sabe
 * si hay tesis, y no se anuncia ni se invita a generar una como si no
 * la hubiera).
 */

export type OverviewThesisLike = {
  id: number;
  version: number;
  status: string;
  created_at?: string | null;
  executive_summary?: string | null;
  shared?: boolean;
  rating?: string | null;
  /** Texto narrativo para el resumen llano (qué hace / cómo gana / riesgos);
   *  opcional: si el payload no lo trae, el panel simplemente no se pinta. */
  narrative_sections?: Array<{ titulo: string; parrafos: string[] }> | null;
  thesis_markdown?: string | null;
  hypothesis?: string | null;
  invalidation_criteria?: string[] | null;
  /** Sello Lean opcional (solo si la prueba compiló); ausente = sin insignia. */
  lean_seal?: unknown;
};

export type OverviewThesisWorkspace = {
  thesis: OverviewThesisLike | null;
  /** Fecha de la entrada más reciente del historial de versiones. */
  latestUpdatedAt: string | null;
};

export type OverviewThesisResolution =
  | {
      state: 'ok';
      thesis: OverviewThesisLike;
      /** Fecha de la versión vigente, para que un cambio de versión entre visitas se vea con su hora. */
      updatedAt: string | null;
      /** true = la tarjeta usa la tesis del workspace (el snapshot decía otra versión o ninguna). */
      fromWorkspace: boolean;
    }
  | { state: 'none' }
  | { state: 'unknown' };

/** Versión publicable en la ficha: entero positivo; v0, v-3, v1.5 o NaN
 *  no es una tesis, es una lectura rota (unknown, nunca «no hay tesis»). */
function validVersion(version: unknown): version is number {
  return Number.isInteger(version) && (version as number) > 0;
}

/** Fecha enseñable: real, no anterior a 1990 ni futura (un día de
 *  tolerancia por husos). Una imposible se lee como no declarada. */
function usableDate(value: string | null | undefined, now: Date): string | null {
  if (typeof value !== 'string' || !value.trim()) return null;
  const parsed = new Date(value);
  if (!Number.isFinite(parsed.getTime())) return null;
  if (parsed.getUTCFullYear() < 1990) return null;
  if (parsed.getTime() > now.getTime() + 24 * 60 * 60 * 1000) return null;
  return value;
}

export function resolveOverviewThesis(
  snapshotThesis: OverviewThesisLike | null,
  workspace: OverviewThesisWorkspace | null,
  now: Date = new Date(),
): OverviewThesisResolution {
  if (workspace === null) return { state: 'unknown' };
  if (workspace.thesis === null) return { state: 'none' };
  if (!validVersion(workspace.thesis.version)) return { state: 'unknown' };
  const updatedAt =
    usableDate(workspace.latestUpdatedAt, now) ??
    usableDate(workspace.thesis.created_at, now);
  if (
    snapshotThesis !== null &&
    validVersion(workspace.thesis.id) &&
    snapshotThesis.id === workspace.thesis.id &&
    snapshotThesis.version === workspace.thesis.version &&
    snapshotThesis.status === workspace.thesis.status &&
    Boolean(snapshotThesis.shared) === Boolean(workspace.thesis.shared)
  ) {
    return { state: 'ok', thesis: snapshotThesis, updatedAt, fromWorkspace: false };
  }
  return { state: 'ok', thesis: workspace.thesis, updatedAt, fromWorkspace: true };
}
