/**
 * Feedback de soporte (1.000 MAU): validación pura del mensaje.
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
/** Mensajes por usuario y día (freno anti-abuso en el endpoint). */
export const FEEDBACK_DAILY_LIMIT = 5;

export type FeedbackInput = {
    category: FeedbackCategory;
    message: string;
    /** Ruta donde estaba el usuario, reducida a bucket grueso. */
    page: string;
};

function cleanLine(value: string, max: number): string {
    // Sin saltos de línea: nada de inyección de cabeceras en el correo.
    return value.replace(/[\r\n]+/g, ' ').replace(/\s+/g, ' ').trim().slice(0, max);
}

export function parseFeedback(body: unknown): FeedbackInput | null {
    if (!body || typeof body !== 'object' || Array.isArray(body)) return null;
    const { category, message, page } = body as {
        category?: unknown; message?: unknown; page?: unknown;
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
    return { category: category as FeedbackCategory, message: text, page: pageBucket };
}

export function feedbackEnabled(env: Record<string, string | undefined>): boolean {
    return env.SUPPORT_FEEDBACK_ENABLED === 'true';
}

/** Asunto y cuerpo del correo a soporte. Todo lo del usuario va acotado. */
export function buildFeedbackEmail(args: {
    input: FeedbackInput;
    userEmail: string;
}): { subject: string; text: string } {
    const { input } = args;
    return {
        subject: `[GerarAI support] ${input.category} at ${cleanLine(input.page, 80)}`,
        text: [
            `Category: ${input.category}`,
            `Page: ${cleanLine(input.page, 80)}`,
            `User: ${cleanLine(args.userEmail, 200)}`,
            '',
            input.message,
        ].join('\n'),
    };
}
