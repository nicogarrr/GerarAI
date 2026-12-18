/**
 * Prioridad elegible de una regla de alerta: la misma escala que pinta
 * la bandeja (sin «info», que es el suelo del triaje para ruido
 * caducado, no una prioridad que se pida).
 *
 * Defecto «medium» en todas las superficies —formulario, server action
 * y API—: sin elección expresa una regla no nace crítica/alta ni
 * alimenta «por revisar». La severidad elegida se guarda en la regla,
 * cada disparo la hereda y la bandeja/contadores leen su severidad
 * efectiva (el triaje puede degradar noticias de opinión/genéricas o
 * sin titular/fuente; nunca sube la elegida).
 */
export type AlertSeverity = 'critical' | 'high' | 'medium' | 'low';

export const ALERT_SEVERITIES: readonly AlertSeverity[] = [
  'critical',
  'high',
  'medium',
  'low',
];

export const DEFAULT_ALERT_SEVERITY: AlertSeverity = 'medium';

/** Valor guardado/elegido válido o el defecto; nunca se inventa otra. */
export function normalizeAlertSeverity(value: unknown): AlertSeverity {
  return ALERT_SEVERITIES.includes(value as AlertSeverity)
    ? (value as AlertSeverity)
    : DEFAULT_ALERT_SEVERITY;
}
