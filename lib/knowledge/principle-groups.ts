/**
 * Agrupa la página de principios por identidad canónica para la cola de
 * revisión: un principio marcado como duplicado semántico de otro
 * (`semantic_duplicate_of_id` / `canonical_principle_id`) no ocupa una
 * tarjeta suelta como si fuera nuevo; viaja plegado bajo su grupo, con
 * conteo, y sigue siendo desplegable y decidible uno a uno (nada se
 * auto-aprueba ni se oculta: la suma de miembros de todos los grupos es
 * exactamente la página recibida).
 *
 * El backend ordena la cola `proposed` por esta misma identidad, así que
 * los miembros de un grupo llegan contiguos y casi siempre en la misma
 * página; si un grupo se parte entre páginas, cada página pliega los
 * miembros que trae y el resumen de cola del backend declara el total
 * de duplicados marcados en toda la cola.
 */
export type GroupablePrinciple = {
  id: number;
  semantic_duplicate_of_id: number | null;
  canonical_principle_id: number | null;
};

export type PrincipleGroup<T extends GroupablePrinciple> = {
  /** Id canónico del grupo; null = principio sin duplicados marcados. */
  canonicalId: number | null;
  /** Representante visible: el canónico si está en la página, si no el primero. */
  representative: T;
  /** Resto de miembros, plegados bajo el desplegable del grupo. */
  folded: T[];
};

/** Identidad de grupo: canónico declarado o destino del duplicado semántico. */
export function principleGroupKey(principle: GroupablePrinciple): number | null {
  return principle.canonical_principle_id ?? principle.semantic_duplicate_of_id ?? null;
}

export function groupPrinciples<T extends GroupablePrinciple>(principles: T[]): PrincipleGroup<T>[] {
  const groups: PrincipleGroup<T>[] = [];
  const byKey = new Map<number, PrincipleGroup<T>>();
  for (const principle of principles) {
    const key = principleGroupKey(principle);
    // El propio canónico (sin marca de duplicado) se une al grupo de sus
    // duplicados si aparece en la página, venga antes o después.
    const ownKey = key ?? principle.id;
    const existing = byKey.get(ownKey);
    if (!existing) {
      const group: PrincipleGroup<T> = {
        canonicalId: key,
        representative: principle,
        folded: [],
      };
      byKey.set(ownKey, group);
      groups.push(group);
      continue;
    }
    if (existing.canonicalId === null && key !== null) existing.canonicalId = key;
    if (principle.id === ownKey && existing.representative.id !== ownKey) {
      // Llegó el canónico tras sus duplicados: pasa a representante y el
      // anterior representante se pliega, sin perder a nadie.
      existing.folded.unshift(existing.representative);
      existing.representative = principle;
    } else {
      existing.folded.push(principle);
    }
  }
  // Un grupo de un solo miembro sin marca no es un grupo: canonicalId
  // null para que la UI no pinte desplegable vacío.
  for (const group of groups) {
    if (group.folded.length === 0) group.canonicalId = null;
  }
  return groups;
}

/** Miembros totales de los grupos: debe cuadrar con la página recibida. */
export function groupedPrincipleCount<T extends GroupablePrinciple>(groups: PrincipleGroup<T>[]): number {
  return groups.reduce((total, group) => total + 1 + group.folded.length, 0);
}
