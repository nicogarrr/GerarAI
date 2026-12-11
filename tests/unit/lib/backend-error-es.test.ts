import { readdirSync, readFileSync } from 'node:fs';
import path from 'node:path';
import { describe, expect, it } from 'vitest';
import { looksEnglish, spanishBackendMessage } from '@/lib/research/backend-error-es';
import { AppError, getFriendlyErrorMessage } from '@/lib/types/errors';

// Los `detail` del motor llegaban a la UI en inglés (página de cartera,
// resultados de server actions, toasts «Holding no encontrado»).
describe('textos de error del motor en español', () => {
  it('traduce los rechazos conocidos de cartera y movimientos', () => {
    expect(spanishBackendMessage('Holding not found')).toBe('Esa posición ya no existe. Recarga la página.');
    expect(spanishBackendMessage('Transaction not found')).toMatch(/^Ese movimiento ya no existe/);
    expect(spanishBackendMessage('Insufficient shares for sale')).toMatch(/^No puedes vender más acciones/);
    expect(spanishBackendMessage('Position cannot mix transaction currencies')).toMatch(/otra divisa/);
    expect(spanishBackendMessage('Company AAPL not found')).toBe('No se encontró la empresa.');
    expect(spanishBackendMessage("Workflow 'x' not found")).toMatch(/^No se encontró/);
  });

  it('estado HTTP sin detail y motor caído', () => {
    expect(spanishBackendMessage('500 Internal Server Error')).toMatch(/motor de análisis no responde/);
    expect(spanishBackendMessage('404 Not Found')).toMatch(/^No se encontró/);
    expect(spanishBackendMessage('Research engine unavailable for /api/portfolio/summary (timeout); reintenta en unos segundos.')).toMatch(/no responde/);
  });

  it('el español del motor pasa intacto y la referencia se conserva', () => {
    expect(spanishBackendMessage('Sin velas disponibles')).toBe('Sin velas disponibles');
    expect(spanishBackendMessage('rango maximo: 366 dias')).toBe('rango maximo: 366 dias');
    expect(spanishBackendMessage('La importación Flex no está habilitada para esta cuenta.')).toMatch(/^La importación Flex/);
    expect(spanishBackendMessage('Thesis generation failed (ref ab12)')).toBe('No se pudo generar la tesis (ref ab12). Inténtalo de nuevo.');
  });

  it('cubre los huecos de tesis: equipo de expertos, su ejecución y la generación fallida', () => {
    expect(spanishBackendMessage('Expert team is off')).toBe('El equipo de expertos no está activado.');
    expect(spanishBackendMessage('Expert thesis run not found')).toBe('No se encontró la ejecución del equipo de expertos.');
    expect(spanishBackendMessage('Thesis generation failed (ref ab12)')).toBe('No se pudo generar la tesis (ref ab12). Inténtalo de nuevo.');
    expect(spanishBackendMessage('Value error, Thesis generation failed (ref Zz-9)')).toBe('No se pudo generar la tesis (ref Zz-9). Inténtalo de nuevo.');
  });

  it('los toasts ya no mezclan idiomas («Holding no encontrado»)', () => {
    const err = new AppError('Holding not found', 'RESEARCH_API_ERROR', 404);
    expect(getFriendlyErrorMessage(err)).toBe('Esa posición ya no existe. Recarga la página.');
    expect(getFriendlyErrorMessage(new AppError('Tenant context required', 'RESEARCH_API_ERROR', 400))).not.toMatch(/tenant|context|required/i);
  });

  it('traduce los rechazos de infraestructura y de acceso (auth, rate limit, tenant)', () => {
    expect(spanishBackendMessage('Authentication backend unavailable')).toMatch(/autenticaci/i);
    expect(spanishBackendMessage('Authentication backend unavailable')).not.toMatch(/backend|unavailable/i);
    expect(spanishBackendMessage('Rate limit backend unavailable')).toMatch(/control de peticiones/i);
    expect(spanishBackendMessage('Rate limit backend unavailable')).not.toMatch(/backend|unavailable/i);
    expect(spanishBackendMessage('Research authentication is not configured')).not.toMatch(/research|authentication|configured/i);
    expect(spanishBackendMessage('Tenant access is not active')).toMatch(/cuenta/i);
    expect(spanishBackendMessage('Tenant access is not active')).not.toMatch(/tenant|access|active/i);
  });

  it('traduce las validaciones pydantic de cartera, alertas y plan (con y sin prefijo «Value error, »)', () => {
    expect(spanishBackendMessage('currency must be a currency code such as EUR, USD or GBp')).toBe('La divisa debe ser un código como EUR, USD o GBp.');
    expect(spanishBackendMessage('Value error, currency must be a currency code such as EUR, USD or GBp')).toBe('La divisa debe ser un código como EUR, USD o GBp.');
    expect(spanishBackendMessage('currency must be an ISO 4217 code such as EUR or USD')).toBe('La divisa debe ser un código ISO 4217 como EUR o USD.');
    expect(spanishBackendMessage('base_currency must be an ISO 4217 code such as EUR or USD')).toBe('La divisa base debe ser un código ISO 4217 como EUR o USD.');
    expect(spanishBackendMessage('fees allow at most 4 decimal places')).toBe('Las comisiones admiten como máximo 4 decimales.');
    expect(spanishBackendMessage('trade_date cannot be in the future')).toBe('La fecha de la operación no puede ser futura.');
    expect(spanishBackendMessage('Value error, trade_date cannot be in the future')).toBe('La fecha de la operación no puede ser futura.');
    expect(spanishBackendMessage('date cannot be in the future')).toBe('La fecha no puede ser futura.');
    expect(spanishBackendMessage('value must be a finite number')).toBe('El valor debe ser un número finito.');
    expect(spanishBackendMessage('must be at least 0.000001 (6 decimal places)')).toBe('Debe ser al menos 0,000001 (6 decimales).');
    expect(spanishBackendMessage('must be at least 0.0000000001 (10 decimal places)')).toBe('Debe ser al menos 0,0000000001 (10 decimales).');
  });

  it('traduce los «X not found» de memoria, ProPicks y seguimiento', () => {
    expect(spanishBackendMessage('Claim not found')).toBe('No se encontró la afirmación.');
    expect(spanishBackendMessage('Corporate action not found')).toBe('No se encontró la acción corporativa.');
    expect(spanishBackendMessage('Decision lesson not found')).toBe('No se encontró la lección de decisiones.');
    expect(spanishBackendMessage('Investment principle not found')).toBe('No se encontró el principio de inversión.');
    expect(spanishBackendMessage('KPI candidate not found')).toBe('No se encontró el candidato de KPI.');
    expect(spanishBackendMessage('Management promise not found')).toBe('No se encontró el compromiso de la directiva.');
    expect(spanishBackendMessage('propick run not found')).toBe('No se encontró la ejecución de ProPicks.');
    expect(spanishBackendMessage('Research session not found')).toBe('No se encontró la sesión de investigación.');
    expect(spanishBackendMessage('Review not found')).toBe('No se encontró la revisión.');
    expect(spanishBackendMessage('Source not found')).toBe('No se encontró la fuente.');
  });

  it('guard: ningún detail literal en inglés de las rutas del motor llega en inglés', () => {
    const dir = path.join(process.cwd(), 'data-engine/app/api/routes');
    const details = new Set<string>();
    for (const file of readdirSync(dir).filter((f) => f.endsWith('.py'))) {
      const src = readFileSync(path.join(dir, file), 'utf8');
      for (const m of src.matchAll(/detail=(f?)"([^"]+)"/g)) {
        details.add(m[1] ? m[2].replace(/\{[^}]*\}/g, 'X1') : m[2]);
      }
    }
    expect(details.size).toBeGreaterThan(50);
    const leaks = [...details].filter((d) => looksEnglish(d) && looksEnglish(spanishBackendMessage(d)));
    expect(leaks).toEqual([]);
    const english = [...details].filter((d) => looksEnglish(d));
    expect(english.length).toBeGreaterThan(20);
  });

  it('429/503 de la compuerta de admision se traducen y no parecen una caida', () => {
    expect(spanishBackendMessage('Too many concurrent tenant requests')).toBe('Hay varias consultas en curso. Espera unos segundos y reintenta.');
    expect(spanishBackendMessage('Too many concurrent tenant requests.')).not.toMatch(/[A-Za-z]* tenant/);
    expect(spanishBackendMessage('Database request capacity busy')).toMatch(/muchas consultas a la vez/);
    expect(spanishBackendMessage('Database request capacity busy')).not.toMatch(/no responde/);
  });

  it('un código pelado nunca llega crudo a la UI (auditoría 8 hallazgo 9)', () => {
    // «SIN_DATOS» y «NO_INFO» se colaban: looksEnglish solo reconocía el
    // snake_case en minúsculas y el texto volvía intacto.
    expect(spanishBackendMessage('SIN_DATOS')).toBe('No se pudo completar la operación. Inténtalo de nuevo.');
    expect(spanishBackendMessage('NO_INFO')).toBe('No se pudo completar la operación. Inténtalo de nuevo.');
    expect(spanishBackendMessage('sin_datos')).toBe('No se pudo completar la operación. Inténtalo de nuevo.');
    expect(spanishBackendMessage('NOT_FOUND')).toBe('No se encontró lo que buscas (puede que se haya borrado). Recarga la página.');
    expect(spanishBackendMessage('not_found')).toBe('No se encontró lo que buscas (puede que se haya borrado). Recarga la página.');
    expect(looksEnglish('SIN_DATOS')).toBe(true);
    expect(looksEnglish('NO_INFO')).toBe(true);
  });
});
