/**
 * Lote 19 de cobertura frontend: modulos lib a 0 % medido que los tests de
 * componentes siempre mockeaban: research/analyst-history, research/key-stats,
 * research/what-to-believe (wrappers cacheados de researchRequest) y
 * auth/email (correo de reset opcional via SMTP). Cada test pinea una regla
 * real: ruta, plazo, null honesto ante fallo y SMTP opcional.
 */
import { beforeEach, describe, expect, it, vi } from 'vitest';

const researchMocks = vi.hoisted(() => ({ researchRequest: vi.fn() }));
vi.mock('@/lib/research/client', () => ({ researchRequest: researchMocks.researchRequest }));

const emailMocks = vi.hoisted(() => ({
    smtpConfig: vi.fn(),
    sendMail: vi.fn(async (_mail: { to: string; from: string; subject: string; text: string; html?: string }) => ({})),
    createSmtpTransport: vi.fn(),
    getT: vi.fn(async () => (key: string, vars?: { name?: string }) =>
        vars?.name ? `Hola, ${vars.name}` : `<<${key}>>`),
}));
vi.mock('@/lib/access-request', () => ({ smtpConfig: emailMocks.smtpConfig }));
vi.mock('@/lib/smtp-transport', () => ({ createSmtpTransport: emailMocks.createSmtpTransport }));
vi.mock('@/lib/i18n/server', () => ({ getT: emailMocks.getT }));

import { getAnalystHistory } from '@/lib/research/analyst-history';
import { getKeyStats } from '@/lib/research/key-stats';
import { getWhatToBelieve } from '@/lib/research/what-to-believe';
import { isPasswordResetEmailConfigured, sendPasswordResetEmail } from '@/lib/auth/email';

beforeEach(() => {
    vi.clearAllMocks();
    emailMocks.createSmtpTransport.mockReturnValue({ sendMail: emailMocks.sendMail });
});

describe('research/analyst-history: historial de analistas, null honesto ante fallo', () => {
    it('exito: devuelve los datos del endpoint con su ruta y plazo de 25 s', async () => {
        researchMocks.researchRequest.mockResolvedValueOnce({ rows: 3 });
        await expect(getAnalystHistory('AAPL ODD$')).resolves.toEqual({ rows: 3 });
        expect(researchMocks.researchRequest).toHaveBeenCalledWith(
            '/api/companies/AAPL%20ODD%24/analyst-history', { timeoutMs: 25000 });
    });
    it('fallo del motor: null, nunca cifras inventadas', async () => {
        researchMocks.researchRequest.mockRejectedValueOnce(new Error('motor caido'));
        await expect(getAnalystHistory('MSFT')).resolves.toBeNull();
    });
});

describe('research/key-stats: datos clave de la ficha, plazo de 14 s', () => {
    it('exito: ruta correcta con el ticker escapado', async () => {
        researchMocks.researchRequest.mockResolvedValueOnce({ beta: 1.2 });
        await expect(getKeyStats('IBE.MC')).resolves.toEqual({ beta: 1.2 });
        expect(researchMocks.researchRequest).toHaveBeenCalledWith(
            '/api/companies/IBE.MC/key-stats', { timeoutMs: 14000 });
    });
    it('fallo: null', async () => {
        researchMocks.researchRequest.mockRejectedValueOnce(new Error('timeout'));
        await expect(getKeyStats('SAN.MC')).resolves.toBeNull();
    });
});

describe('research/what-to-believe: WACC implicito y DCF inverso, plazo de 25 s', () => {
    it('exito: ruta de valoracion con el ticker escapado', async () => {
        researchMocks.researchRequest.mockResolvedValueOnce({ impliedWacc: 0.09 });
        await expect(getWhatToBelieve('A/B')).resolves.toEqual({ impliedWacc: 0.09 });
        expect(researchMocks.researchRequest).toHaveBeenCalledWith(
            '/api/valuation/A%2FB/what-to-believe', { timeoutMs: 25000 });
    });
    it('fallo: null', async () => {
        researchMocks.researchRequest.mockRejectedValueOnce(new Error('recalculo fallido'));
        await expect(getWhatToBelieve('GOOG')).resolves.toBeNull();
    });
});

describe('auth/email: SMTP opcional, estado honesto cuando no hay correo', () => {
    it('isPasswordResetEmailConfigured refleja smtpConfig del entorno dado', () => {
        emailMocks.smtpConfig.mockReturnValueOnce({ from: 'a' });
        expect(isPasswordResetEmailConfigured({ SMTP_USER: 'u' })).toBe(true);
        expect(emailMocks.smtpConfig).toHaveBeenCalledWith({ SMTP_USER: 'u' });
        emailMocks.smtpConfig.mockReturnValueOnce(null);
        expect(isPasswordResetEmailConfigured({})).toBe(false);
    });
    it('sin SMTP configurado, el envio falla claro en vez de prometer un correo que no sale', async () => {
        emailMocks.smtpConfig.mockReturnValueOnce(null);
        await expect(sendPasswordResetEmail({ to: 'x@y.z', url: 'https://r' }))
            .rejects.toThrow('SMTP is not configured');
        expect(emailMocks.createSmtpTransport).not.toHaveBeenCalled();
    });
    it('con SMTP: saludo con nombre recortado, enlace en el cuerpo y subject traducido', async () => {
        emailMocks.smtpConfig.mockReturnValue({ from: 'bot@x.y' });
        await sendPasswordResetEmail({ to: 'u@v.w', name: '  Ana  ', url: 'https://reset/abc' });
        expect(emailMocks.sendMail).toHaveBeenCalledWith(expect.objectContaining({
            from: 'bot@x.y', to: 'u@v.w', subject: '<<emails.passwordReset.subject>>',
        }));
        const text = emailMocks.sendMail.mock.calls[0]![0].text;
        expect(text).toContain('Hola, Ana');
        expect(text).toContain('https://reset/abc');
    });
    it('sin nombre: saludo generico', async () => {
        emailMocks.smtpConfig.mockReturnValue({ from: 'bot@x.y' });
        await sendPasswordResetEmail({ to: 'u@v.w', name: '   ', url: 'https://r' });
        const text = emailMocks.sendMail.mock.calls[0]![0].text;
        expect(text).toContain('<<emails.passwordReset.greeting>>');
        expect(text).not.toContain('Hola,');
    });
});
