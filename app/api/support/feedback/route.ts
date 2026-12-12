import { NextResponse } from 'next/server';

import { smtpConfig } from '@/lib/access-request';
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
 * Feedback de soporte de usuarios con sesión (ver lib/support/feedback.ts).
 *
 * Tras flag `SUPPORT_FEEDBACK_ENABLED=true` y con SMTP configurado: sin
 * alguna de las dos cosas responde 503 `support_unavailable` y la UI
 * ofrece el correo publicado. El mensaje sale por correo al buzón de
 * soporte (replyTo = usuario); no se guarda en base de datos.
 * Freno anti-abuso: FEEDBACK_DAILY_LIMIT mensajes/usuario/día en memoria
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
    let user;
    try {
        user = await requireAuthenticatedUser();
    } catch {
        return NextResponse.json({ code: 'auth_required' }, { status: 401 });
    }
    const smtp = smtpConfig(process.env);
    if (!feedbackEnabled(process.env) || !smtp || !user.email) {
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
    if (overDailyLimit(user.id)) {
        return NextResponse.json({ code: 'rate_limited' }, { status: 429 });
    }
    try {
        const { subject, text } = buildFeedbackEmail({ input, userEmail: user.email });
        const transport = createSmtpTransport(smtp);
        await transport.sendMail({
            from: smtp.from,
            to: SUPPORT_EMAIL,
            replyTo: user.email,
            subject,
            text,
        });
        return NextResponse.json({ code: 'sent' }, { status: 202 });
    } catch {
        console.error('[support] feedback SMTP send failed');
        return NextResponse.json({ code: 'send_failed' }, { status: 502 });
    }
}
