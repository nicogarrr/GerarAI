import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

const page = readFileSync('app/(public)/page.tsx', 'utf8');
const publicSession = readFileSync('lib/auth/public-session.ts', 'utf8');

test('la raiz redirige al panel solo cuando hay sesion (semantica del helper)', async () => {
    // @ts-expect-error TS5097: la extensión explícita la exige node --experimental-strip-types.
    const { landingTargetForSession } = await import('../lib/public/landing-target.ts');
    assert.equal(landingTargetForSession(true), '/inicio');
    assert.equal(landingTargetForSession(false), null);
});

test('la landing resuelve la sesion en servidor y usa el helper', () => {
    // Una sola validacion por peticion, compartida con el shell publico:
    // antes la raiz pagaba dos getSession contra la DB en el mismo render.
    assert.match(page, /getPublicSession\(\)/);
    assert.match(publicSession, /export const getPublicSession = cache\(async \(\) =>/);
    assert.match(publicSession, /readSessionWhenCookies\(requestHeaders, async \(\) =>/);
    assert.match(publicSession, /getSession\(\{ headers: requestHeaders \}\)/);
    assert.match(page, /landingTargetForSession\(Boolean\(session\?\.user\)\)/);
    assert.match(page, /if \(target\) redirect\(target\)/);
});

test('sin sesion resoluble nunca hay redirect (cookie caducada o auth caida)', () => {
    // la sesion se resuelve con .catch(() => null): auth caida => landing
    assert.match(publicSession, /getAuth\(\)\.catch\(\(\) => null\)/);
    assert.match(publicSession, /getSession\([\s\S]*?\.catch\(\(\) => null\)/);
    // y el bypass e2e mantiene la landing alcanzable en los tests de navegador
    assert.match(publicSession, /E2E_AUTH_BYPASS === '1'/);
});
