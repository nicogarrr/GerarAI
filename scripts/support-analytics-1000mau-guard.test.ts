import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
// @ts-expect-error TS5097: node strip-types needs the source extension.
const analytics = await import('../lib/analytics/aggregate.ts');
// @ts-expect-error TS5097: node strip-types needs the source extension.
const feedback = await import('../lib/support/feedback.ts');
// @ts-expect-error TS5097: node strip-types needs the source extension.
const { requiresSession } = await import('../lib/auth/session-gate.ts');

// Frente profesional 1.000 MAU (soporte + analítica RGPD): el contador
// agregado no puede contener PII ni por la puerta de atrás, todo nace
// apagado tras flag y el feedback no puede inyectar cabeceras de correo.

test('la ruta se reduce a bucket grueso: nunca ticker, id ni query', () => {
    assert.equal(analytics.routeBucket('/research/AAPL?tab=tesis'), 'research');
    assert.equal(analytics.routeBucket('/portfolio'), 'portfolio');
    assert.equal(analytics.routeBucket('/'), 'landing');
    assert.equal(analytics.routeBucket('/t/token-secreto'), 'other');
    assert.equal(analytics.routeBucket(42), 'other');
});

test('el beacon solo acepta evento de lista blanca sin campos extra', () => {
    assert.deepEqual(
        analytics.parseAnalyticsHit({ event: 'page_view', path: '/taxes' }),
        { event: 'page_view', bucket: 'taxes' },
    );
    // PII colada = hit inválido, no hit «limpiado».
    assert.equal(analytics.parseAnalyticsHit({ event: 'page_view', path: '/taxes', userId: 'u1' }), null);
    assert.equal(analytics.parseAnalyticsHit({ event: 'click', path: '/taxes' }), null);
    assert.equal(analytics.parseAnalyticsHit({ event: 'page_view', path: 'https://evil.example' }), null);
    assert.equal(analytics.parseAnalyticsHit(null), null);
});

test('analítica apagada por defecto, retención 90 días y k-anonimato', () => {
    assert.equal(analytics.analyticsEnabled({}), false);
    assert.equal(analytics.analyticsEnabled({ ANALYTICS_AGGREGATE_ENABLED: 'true' }), true);
    const now = new Date('2026-12-12T00:00:00Z');
    assert.equal(analytics.analyticsDay(now), '2026-12-12');
    assert.equal(
        analytics.analyticsExpiresAt(now).toISOString(),
        new Date(now.getTime() + 90 * 24 * 60 * 60 * 1000).toISOString(),
    );
    assert.deepEqual(
        analytics.suppressSmallBuckets([{ count: 3 }, { count: 5 }, { count: 100 }]),
        [{ count: 5 }, { count: 100 }],
    );
    // El beacon respeta opt-out, GPC y DNT; el layout lo monta tras flag.
    const beacon = readFileSync(new URL('../components/analytics/AnalyticsBeacon.tsx', import.meta.url), 'utf8');
    assert.match(beacon, /ANALYTICS_OPT_OUT_KEY/);
    assert.match(beacon, /globalPrivacyControl/);
    assert.match(beacon, /doNotTrack/);
    const layout = readFileSync(new URL('../app/layout.tsx', import.meta.url), 'utf8');
    assert.match(layout, /NEXT_PUBLIC_ANALYTICS_AGGREGATE_ENABLED === 'true'/);
});

test('feedback: validación, anti-inyección de cabeceras y flag', () => {
    assert.equal(feedback.feedbackEnabled({}), true);
    assert.equal(feedback.feedbackEnabled({ SUPPORT_FEEDBACK_ENABLED: 'false' }), false);
    assert.equal(feedback.feedbackEnabled({ SUPPORT_FEEDBACK_ENABLED: 'true' }), true);
    const ok = feedback.parseFeedback({ category: 'bug', message: 'La cartera no cuadra hoy', page: '/portfolio?x=1' });
    assert.deepEqual(ok, { category: 'bug', message: 'La cartera no cuadra hoy', page: '/portfolio', email: null, spam: false });
    assert.equal(feedback.parseFeedback({ category: 'spam', message: 'La cartera no cuadra hoy' }), null);
    assert.equal(feedback.parseFeedback({ category: 'bug', message: 'corto' }), null);
    assert.equal(feedback.parseFeedback({ category: 'bug', message: 'x'.repeat(2001) }), null);
    const mail = feedback.buildFeedbackEmail({
        input: { category: 'bug', message: 'Hola\r\nBcc: evil@example.com', page: '/help\r\nX-Injected: 1', email: null, spam: false },
        userEmail: 'user@example.com\r\nBcc: evil@example.com',
    });
    assert.doesNotMatch(mail.subject, /[\r\n]/);
    assert.match(mail.subject, /\[GerarAI support\] bug/);
    // Contacto público sin sesión: correo de respuesta validado y honeypot.
    const pub = feedback.parseFeedback({ category: 'account', message: 'No puedo entrar en mi cuenta', page: '/help', email: ' Persona@Example.com ' });
    assert.ok(pub);
    const pubEmail = pub.email;
    assert.equal(pubEmail, 'persona@example.com');
    assert.ok(pubEmail);
    const invalidEmail = feedback.parseFeedback({ category: 'bug', message: 'La cartera no cuadra hoy', email: 'no-es-correo' });
    assert.ok(invalidEmail);
    assert.equal(invalidEmail.email, null);
    const honeypot = feedback.parseFeedback({ category: 'bug', message: 'La cartera no cuadra hoy', website: 'http://spam' });
    assert.ok(honeypot);
    assert.equal(honeypot.spam, true);
    const anon = feedback.buildFeedbackEmail({ input: pub, userEmail: pubEmail, authenticated: false });
    assert.match(anon.text, /no session/);
    // La página de estado y el contacto son públicos; la sesión, si la hay,
    // manda sobre el correo declarado y el límite sin sesión va por IP hasheada.
    assert.equal(requiresSession('/estado'), false);
    assert.equal(requiresSession('/help'), false);
    const route = readFileSync(new URL('../app/api/support/feedback/route.ts', import.meta.url), 'utf8');
    assert.match(route, /requireAuthenticatedUser\(\)\.catch\(\(\) => null\)/);
    assert.match(route, /email_required/);
    assert.match(route, /input\.spam/);
    assert.match(route, /hashIp\(clientIp/);
    assert.doesNotMatch(route, /auth_required/);
    assert.match(route, /support_unavailable/);
});
