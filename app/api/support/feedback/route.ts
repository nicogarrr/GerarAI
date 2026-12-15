import { NextResponse } from 'next/server';

import { smtpConfig } from '@/lib/access-request';
import { clientIp, hashIp } from '@/lib/access-request-ip';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { SUPPORT_EMAIL } from '@/lib/config/brand';
import { createSmtpTransport } from '@/lib/smtp-transport';
import {
    buildFeedbackEmail,
    FEEDBACK_DAILY_LIMIT,
    feedbackEnabled,
    parseFeedback,
} from '@/lib/support/feedback';

/**
 * Feedback de soporte público (ver lib/support/feedback.ts): /help es
 * pública y exigir sesión dejaba fuera justo a quien tiene un problema de
 * acceso. Con sesión manda su correo; sin sesión se exige un correo de
 * respuesta válido en el cuerpo.
 *
 * Tras flag `SUPPORT_FEEDBACK_ENABLED=true` y con SMTP configurado: sin
 * alguna de las dos cosas responde 503 `support_unavailable` y la UI lo
 * dice sin inventar un correo alternativo que quizá no está publicado.
 * El mensaje sale por correo al buzón de soporte (replyTo = remitente);
 * no se guarda en base de datos.
 * Freno anti-abuso: honeypot (202 sin enviar), FEEDBACK_DAILY_LIMIT
 * mensajes/día por usuario o por IP hasheada (nunca en claro) en memoria
 * del proceso (con varias instancias es por instancia; el objetivo es
 * cortar el spam accidental o abusivo, no una cuota exacta).
 */
export const runtime = 'nodejs';
export const dynamic = 'force-dynamic';

const MAX_BODY_BYTES = 8192;
const sentToday = new Map<string, { day: string; count: number }>();

function overDailyLimit(userId: string): boolean {
    const day = new Date().toISOString().slice(0, 10);
    const row = sentToday.get(userId);
    if (!row || row.day !== day) {
        sentToday.set(userId, { day, count: 1 });
        if (sentToday.size > 10_000) sentToday.clear();
        return false;
    }
    row.count += 1;
    return row.count > FEEDBACK_DAILY_LIMIT;
}

export async function POST(request: Request) {
    // Sesión opcional: si la hay, su correo manda; si no, el declarado.
    const user = await requireAuthenticatedUser().catch(() => null);
    const smtp = smtpConfig(process.env);
    if (!feedbackEnabled(process.env) || !smtp || !SUPPORT_EMAIL) {
        return NextResponse.json({ code: 'support_unavailable' }, { status: 503 });
    }
    const raw = await request.text().catch(() => '');
    if (raw.length > MAX_BODY_BYTES) {
        return NextResponse.json({ code: 'too_large' }, { status: 413 });
    }
    let body: unknown = null;
    try {
        body = JSON.parse(raw);
    } catch {
        return NextResponse.json({ code: 'invalid' }, { status: 400 });
    }
    const input = parseFeedback(body);
    if (!input) {
        return NextResponse.json({ code: 'invalid' }, { status: 400 });
    }
    if (input.spam) {
        // Honeypot: como si hubiera salido, sin enviar nada.
        return NextResponse.json({ code: 'sent' }, { status: 202 });
    }
    const replyTo = user?.email ?? input.email;
    if (!replyTo) {
        return NextResponse.json({ code: 'email_required' }, { status: 400 });
    }
    const limitKey = user
        ? `user:${user.id}`
        : `ip:${hashIp(clientIp(request.headers.get('x-forwarded-for'), request.headers.get('x-real-ip')), process.env.BETTER_AUTH_SECRET ?? '')}`;
    if (overDailyLimit(limitKey)) {
        return NextResponse.json({ code: 'rate_limited' }, { status: 429 });
    }
    try {
        const { subject, text } = buildFeedbackEmail({ input, userEmail: replyTo, authenticated: Boolean(user) });
        const transport = createSmtpTransport(smtp);
        await transport.sendMail({
            from: smtp.from,
            to: SUPPORT_EMAIL,
            replyTo,
            subject,
            text,
        });
        return NextResponse.json({ code: 'sent' }, { status: 202 });
    } catch {
        console.error('[support] feedback SMTP send failed');
        return NextResponse.json({ code: 'send_failed' }, { status: 502 });
    }
}
