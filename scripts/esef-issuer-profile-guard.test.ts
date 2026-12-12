/** QA 18 (sustituido 2026-12-12, ronda enfocada guards): la decision
 *  FMP/ESEF/SEC por perfil del emisor solo existia para los botones de
 *  administracion de la ficha, retirados en la auditoria 5 (11-dic-2026):
 *  el refresco es trabajo del sistema. El guard original protegia una
 *  decision que ya no existe; este protege que no vuelva a la ficha.
 * Ejecución: node --experimental-strip-types --test scripts/esef-issuer-profile-guard.test.ts
 */
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

const page = readFileSync('app/(root)/research/[ticker]/page.tsx', 'utf8');

test('la ficha no decide proveedor de fundamentales ni ofrece refresco manual', () => {
    assert.doesNotMatch(page, /isEsefIssuerProfile|fmpCovers/);
    assert.doesNotMatch(page, /fichaRefreshFinancials/);
    assert.match(page, /sin botones de administración en la/);
});
