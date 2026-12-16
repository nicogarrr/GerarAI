/**
 * Auditoría visual 2026-12-12 (equipo 3): /alerts pintaba la lista de
 * reglas DOS veces (carga/vacío/error/lista, luego «Disparadas» y otra vez
 * la misma lista), así que con cientos de reglas el ruido se duplicaba y
 * las disparadas quedaban enterradas entre las dos copias, justo lo que el
 * comentario «Disparadas ANTES de la lista» quería evitar. Además la
 * primera copia del error no tenía botón de reintento.
 */
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

const manager = readFileSync('components/alerts/AlertsManager.tsx', 'utf8');
const page = readFileSync('app/(root)/alerts/page.tsx', 'utf8');

test('la lista de reglas se pinta una sola vez', () => {
    assert.equal((manager.match(/<AlertsList\b/g) ?? []).length, 1);
    assert.equal((manager.match(/common\.states\.loadingAlerts/g) ?? []).length, 2, 'carga de la lista + fallback de Suspense');
});

test('las disparadas van antes que la lista de reglas', () => {
    const triggered = manager.indexOf("id=\"disparadas\"");
    const list = manager.indexOf('<AlertsList');
    assert.ok(triggered > -1 && list > -1 && triggered < list);
});

test('la radiografía de cartera no empuja las disparadas en /alerts', () => {
    // La misma tarjeta vive en Cartera: en Alertas es contexto y va tras
    // el gestor (disparadas + reglas), una sola vez, para que la primera
    // pantalla móvil sea lo que ha saltado.
    assert.equal((page.match(/<PortfolioXraySection \/>/g) ?? []).length, 1);
    const gestor = page.indexOf('<AlertsManager');
    const radiografia = page.indexOf('<PortfolioXraySection />');
    assert.ok(gestor > -1 && radiografia > -1 && gestor < radiografia);
});

test('el error de carga conserva su reintento', () => {
    assert.match(manager, /<SectionLoadError[\s\S]{0,300}onRetry=\{\(\) => void loadAlerts\(\)\}/);
});
