/**
 * Plazo máximo que un esqueleto puede estar en pantalla sin datos antes de
 * declararse vencido (skeletons «Cargando…» que nunca resolvían en
 * /discover, /portfolio, /research y /screeners). 15 s cubre el presupuesto
 * de lectura rápida del motor (8 s + un reintento, ver
 * lib/research/client.ts) sin dejar la pantalla colgada un minuto.
 *
 * Vive en un módulo compartido SIN 'use client' a propósito: los
 * loading.tsx y las páginas servidor interpolan DEGRADED_TIMEOUT_SECONDS
 * en el texto del aviso, y una constante importada desde un módulo cliente
 * llega al servidor como referencia cliente, no como número (en
 * /recomendaciones se veía el texto bruto del error en vez de «15»).
 * El componente cliente (components/ui/degraded-state.tsx) lo importa de
 * aquí; nadie debe volver a definirlo ni reexportarlo desde allí.
 * Lo fija scripts/degraded-timeout-boundary-guard.test.ts.
 */
export const DEGRADED_TIMEOUT_MS = 15_000;

export const DEGRADED_TIMEOUT_SECONDS = DEGRADED_TIMEOUT_MS / 1000;
