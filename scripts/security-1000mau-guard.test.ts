import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
// @ts-expect-error TS5097: node strip-types needs the source extension.
const { buildAuthRateLimit } = await import('../lib/better-auth/rate-limit.ts');
// @ts-expect-error TS5097: node strip-types needs the source extension.
const { buildSessionPolicy } = await import('../lib/better-auth/session-policy.ts');
// @ts-expect-error TS5097: node strip-types needs the source extension.
const { buildSecurityTxt } = await import('../lib/security/security-txt.ts');
// @ts-expect-error TS5097: node strip-types needs the source extension.
const { requiresSession } = await import('../lib/auth/session-gate.ts');

// Frente profesional 1.000 MAU (seguridad): la verificación 2FA no puede
// heredar el cupo general de /api/auth, la sesión no puede depender de los
// valores por defecto de la librería y el canal de reporte responsable
// tiene que existir sin publicar el correo interno de soporte.

test('verify-totp y verify-backup-code tienen cupo estricto propio', () => {
    const rules = buildAuthRateLimit({ hasDatabase: true, env: { NODE_ENV: 'production' } }).customRules;
    for (const path of [
        '/two-factor/verify-totp',
        '/two-factor/verify-backup-code',
        '/two-factor/enable',
        '/two-factor/disable',
        '/two-factor/generate-backup-codes',
    ]) {
        const rule = rules?.[path];
        assert.ok(rule && typeof rule === 'object', `falta regla para ${path}`);
        assert.ok(rule.max <= 5, `${path} permite demasiados intentos`);
        assert.ok(rule.window >= 60, `${path} ventana demasiado corta`);
    }
    // Acceso por username: tan duro como el integrado de email (3/10 s).
    assert.deepEqual(rules?.['/sign-in/username'], { window: 10, max: 3 });
    // Sin regla propia para /sign-in/email: la integrada es más estricta.
    assert.equal(rules?.['/sign-in/email'], undefined);
    // Alta acotada: cada signup crea cuenta pending y correo de aprobación;
    // no puede heredar el cupo general de 100/min.
    assert.deepEqual(rules?.['/sign-up/email'], { window: 60, max: 5 });
});

test('la política de sesión es explícita y la revocación es inmediata', () => {
    const session = buildSessionPolicy();
    assert.equal(session.expiresIn, 60 * 60 * 24 * 7);
    assert.equal(session.updateAge, 60 * 60 * 24);
    assert.equal(session.freshAge, 60 * 60 * 24);
    // Sin cookieCache: revocar desde «Sesiones y dispositivos» surte
    // efecto en la siguiente petición, no al caducar una caché.
    assert.equal(session.cookieCache?.enabled, false);
    const source = readFileSync(new URL('../lib/better-auth/auth.ts', import.meta.url), 'utf8');
    assert.match(source, /session:\s*buildSessionPolicy\(\)/);
});

test('security.txt apunta al advisory privado y no filtra correo interno', () => {
    const txt = buildSecurityTxt({ now: new Date('2026-12-12T00:00:00Z') });
    assert.match(txt, /Contact: https:\/\/github\.com\/nicogarrr\/GerarAI\/security\/advisories\/new/);
    assert.match(txt, /Expires: 2027-12-12T00:00:00\.000Z/);
    assert.doesNotMatch(txt, /mailto:/);
    const withMail = buildSecurityTxt({
        now: new Date('2026-12-12T00:00:00Z'),
        publicSupportEmail: 'soporte@example.com',
        siteUrl: 'https://gerarai.example.com/',
    });
    assert.match(withMail, /Contact: mailto:soporte@example\.com/);
    assert.match(withMail, /Canonical: https:\/\/gerarai\.example\.com\/\.well-known\/security\.txt/);
    assert.equal(requiresSession('/.well-known/security.txt'), false);
    // Un valor que no es correo no se publica.
    assert.doesNotMatch(
        buildSecurityTxt({ publicSupportEmail: 'cambia-esto' }),
        /mailto:/,
    );
});
