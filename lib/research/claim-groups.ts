// @ts-expect-error TS5097: node --test (--experimental-strip-types) necesita la extensión.
import { t as esT, type TranslationKey, type TranslationVars } from '../i18n/t.ts';

/** Traductor del idioma elegido; por defecto el español de referencia. */
type TiFn = (key: TranslationKey, vars?: TranslationVars) => string;

/** Clave de dedup: sin acentos, mayúsculas ni puntuación; NASDAW es NASDAQ. */
export function normalizedClaimText(value: unknown): string {
  return String(value ?? '')
    .replace(/\bNASDAW\b/gi, 'NASDAQ')
    .normalize('NFKD')
    .replace(/[\u0300-\u036f]/g, '')
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, ' ')
    .trim();
}

type ClaimLike = {
  id?: number | null;
  thesis_version_id: number | null;
  claim_text?: unknown;
  text?: unknown;
  statement?: unknown;
  title?: unknown;
  evidence?: unknown[];
};

/**
 * La misma afirmación repetida dentro de una versión (NVDA: 5 veces) se
 * enseña una vez, quedándose con la copia con más evidencia. Nunca se
 * fusiona entre versiones: la misma frase en v3 y v40 es historia, y
 * borrarla escondería qué cambió. Sin texto conocido solo se deduplica
 * por id repetido.
 */
export function dedupeClaims<T extends ClaimLike>(claims: T[]): T[] {
  const byKey = new Map<string, T>();
  const order: string[] = [];
  for (const claim of claims) {
    const text = normalizedClaimText(claim.claim_text ?? claim.text ?? claim.statement ?? claim.title);
    const key = text
      ? `${claim.thesis_version_id ?? 'manual'}:${text}`
      : claim.id != null
        ? `id:${claim.id}`
        : `row:${order.length}`;
    const existing = byKey.get(key);
    if (!existing) {
      byKey.set(key, claim);
      order.push(key);
    } else if ((claim.evidence?.length ?? 0) > (existing.evidence?.length ?? 0)) {
      byKey.set(key, claim);
    }
  }
  return order.map((key) => byKey.get(key) as T);
}

/** Do not merge claims across thesis versions or assign unknown ids a version. */
export function groupClaimsByVersion<T extends ClaimLike>(
  claims: T[], versions: Array<{ id: number; version: number }>, ti: TiFn = esT,
): Array<{ key: string; label: string; claims: T[] }> {
  const numbers = new Map(versions.map(version => [version.id, version.version]));
  const groups = new Map<string, { key: string; label: string; claims: T[] }>();
  for (const claim of dedupeClaims(claims)) {
    const id = claim.thesis_version_id;
    const key = id == null ? 'manual' : `thesis-${id}`;
    const version = id == null ? null : numbers.get(id);
    const label = id == null ? ti('research.claimGroups.manual')
      : version == null ? ti('research.claimGroups.unknownVersion', { id }) : ti('research.claimGroups.version', { version });
    if (!groups.has(key)) groups.set(key, { key, label, claims: [] });
    groups.get(key)!.claims.push(claim);
  }
  return [...groups.values()];
}
