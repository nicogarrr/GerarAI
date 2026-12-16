/**
 * FICHA-09/RM-04 (auditoría maestra 2026-12-15): las URLs externas que
 * vienen del backend o de otros usuarios se persisten tal cual en varios
 * caminos de ingesta, así que no basta con que sean truthy: solo se enlaza
 * una URL absoluta http(s) con hostname. Cualquier otra cosa
 * (javascript:, data:, protocol-relative, relativa, malformada) se queda
 * como texto plano / ancla inerte.
 *
 * Módulo puro a propósito: importarlo no arrastra componentes a los
 * bundles cliente (presupuesto de módulos, UI-10/QA-06).
 */
export function safeHttpUrl(value: string | null | undefined): string | null {
  if (!value) return null;
  try {
    const url = new URL(value);
    if ((url.protocol === 'https:' || url.protocol === 'http:') && url.hostname) {
      return url.toString();
    }
  } catch {
    // malformada: texto plano
  }
  return null;
}
