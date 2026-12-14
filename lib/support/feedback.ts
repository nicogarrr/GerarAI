/**
 * Feedback de soporte (1.000 MAU): validación pura del mensaje.
 *
 * Público: /help es una página pública y quien no puede entrar (cuenta,
 * acceso) es justo quien necesita contactar. Sin sesión se exige un correo
 * de respuesta válido; con sesión manda el correo de la sesión y el del
 * cuerpo se ignora (nadie escribe «como» otro). Anti-spam en el endpoint:
 * honeypot, límite diario por usuario o por IP hasheada y flag + SMTP.
 *
 * El mensaje NO se guarda en base de datos: sale por el SMTP ya existente
 * al buzón de soporte con `replyTo` del usuario. Sin almacén nuevo no hay
 * superficie RGPD nueva (nada que añadir a export/borrado); la retención
 * es la del buzón, documentada en docs/SOPORTE_ANALITICA_1000_MAU.md.
 * Sin SMTP o con el flag apagado, el endpoint responde 503 honesto y la
 * UI ofrece el correo publicado: nunca se finge un envío.
 */

export const FEEDBACK_CATEGORIES = ['bug', 'data', 'account', 'idea', 'other'] as const;
export type FeedbackCategory = (typeof FEEDBACK_CATEGORIES)[number];

export const FEEDBACK_MESSAGE_MIN = 10;
export const FEEDBACK_MESSAGE_MAX = 2000;
/** Mensajes por usuario (o IP sin sesión) y día (freno anti-abuso). */
export const FEEDBACK_DAILY_LIMIT = 5;

const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/;

export type FeedbackInput = {
    category: FeedbackCategory;
    message: string;
    /** Ruta donde estaba el usuario, reducida a bucket grueso. */
    page: string;
    /** Correo de respuesta declarado (solo se usa sin sesión); null si no vino o no vale. */
    email: string | null;
    /** Campo trampa relleno: el endpoint responde como si enviara y no envía. */
    spam: boolean;
};

function cleanLine(value: string, max: number): string {
    // Sin saltos de línea: nada de inyección de cabeceras en el correo.
    return value.replace(/[\r\n]+/g, ' ').replace(/\s+/g, ' ').trim().slice(0, max);
}

export function parseFeedback(body: unknown): FeedbackInput | null {
    if (!body || typeof body !== 'object' || Array.isArray(body)) return null;
    const { category, message, page, email, website } = body as {
        category?: unknown; message?: unknown; page?: unknown;
        email?: unknown; website?: unknown;
    };
    if (!(FEEDBACK_CATEGORIES as readonly unknown[]).includes(category)) return null;
    if (typeof message !== 'string') return null;
    const text = message.replace(/\r\n/g, '\n').trim();
    if (text.length < FEEDBACK_MESSAGE_MIN || text.length > FEEDBACK_MESSAGE_MAX) return null;
    // Caracteres de control fuera (salvo \n y \t): el correo es texto plano.
    // eslint-disable-next-line no-control-regex
    if (/[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f]/.test(text)) return null;
    const pageBucket = typeof page === 'string' && page.startsWith('/')
        ? cleanLine(page.split(/[?#]/)[0] ?? '/', 80)
        : '/';
    const declared = typeof email === 'string' ? email.trim().toLowerCase() : '';
    return {
        category: category as FeedbackCategory,
        message: text,
        page: pageBucket,
        email: declared.length <= 254 && EMAIL_RE.test(declared) ? declared : null,
        spam: typeof website === 'string' ? website.trim() !== '' : website != null,
    };
}

/**
 * Encendido por defecto (orden de Nicolás, 2026-12-14); apagado de
 * emergencia con SUPPORT_FEEDBACK_ENABLED=false (o 0/off). La puerta
 * real sigue siendo el SMTP: sin SMTP configurado el endpoint responde
 * 503 honesto y la UI ofrece el correo publicado.
 */
export function feedbackEnabled(env: Record<string, string | undefined>): boolean {
    const valor = (env.SUPPORT_FEEDBACK_ENABLED ?? '').trim().toLowerCase();
    return valor !== 'false' && valor !== '0' && valor !== 'off';
}

/** Asunto y cuerpo del correo a soporte. Todo lo del usuario va acotado. */
export function buildFeedbackEmail(args: {
    input: FeedbackInput;
    userEmail: string;
    /** false = mensaje sin sesión: se declara en el correo, no se disfraza. */
    authenticated?: boolean;
}): { subject: string; text: string } {
    const { input } = args;
    return {
        subject: `[GerarAI support] ${input.category} at ${cleanLine(input.page, 80)}`,
        text: [
            `Category: ${input.category}`,
            `Page: ${cleanLine(input.page, 80)}`,
            `User: ${cleanLine(args.userEmail, 200)}${args.authenticated === false ? ' (no session)' : ''}`,
            '',
            input.message,
        ].join('\n'),
    };
}
