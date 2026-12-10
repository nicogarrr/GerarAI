/**
 * Lote 18 de cobertura frontend: lib puras que ningun test importaba
 * (cobertura 0 % medida en el mapa completo): logos/public-ip (anti-SSRF),
 * plan/target-totals, market/quote-metrics, alerts/delivery-labels,
 * access-request-notify y better-auth/account-residue. Cada test pinea una
 * regla real del modulo.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { isPublicIPv4, isPublicIPv6, isPublicIp } from '@/lib/logos/public-ip';
import { overallocatedDimension } from '@/lib/plan/target-totals';
import { datedQuoteMetrics } from '@/lib/market/quote-metrics';
import { etiquetaCanal, etiquetaEstadoEntrega } from '@/lib/alerts/delivery-labels';
import { deleteAuthAccountResidue, type MongoDbLike } from '@/lib/better-auth/account-residue';

const notifyMocks = vi.hoisted(() => ({
    buildNotification: vi.fn(() => ({ subject: 'S', text: 'T' })),
    notifyTarget: vi.fn((): string | null => null),
    smtpConfig: vi.fn((): { from: string } | null => null),
    sendMail: vi.fn(async () => ({})),
    createSmtpTransport: vi.fn(),
}));
vi.mock('@/lib/access-request', () => ({
    buildNotification: notifyMocks.buildNotification,
    notifyTarget: notifyMocks.notifyTarget,
    smtpConfig: notifyMocks.smtpConfig,
}));
vi.mock('@/lib/smtp-transport', () => ({
    createSmtpTransport: notifyMocks.createSmtpTransport,
}));
import { notifyAccessRequest } from '@/lib/access-request-notify';

describe('logos/public-ip: una IP solo es publica si es unicast global de verdad (anti-SSRF)', () => {
    it('IPv4: acepta unicast global, rechaza malformadas y octetos > 255', () => {
        expect(isPublicIPv4('8.8.8.8')).toBe(true);
        expect(isPublicIPv4('1.1.1.1')).toBe(true);
        expect(isPublicIPv4('no-es-ip')).toBe(false);
        expect(isPublicIPv4('256.1.1.1')).toBe(false);
        expect(isPublicIPv4('1.2.3')).toBe(false);
        expect(isPublicIPv4('')).toBe(false);
    });
    it('IPv4: rechaza esta-red, privadas RFC 1918, loopback, multicast/reservadas y CGNAT', () => {
        for (const ip of ['0.1.2.3', '10.0.0.1', '127.0.0.1', '224.0.0.1', '255.255.255.255',
            '100.64.0.1', '100.127.255.255', '172.16.0.1', '172.31.255.255', '192.168.1.1']) {
            expect(isPublicIPv4(ip)).toBe(false);
        }
        // Bordes: justo fuera de CGNAT y de 172.16/12 si son publicas.
        expect(isPublicIPv4('100.128.0.1')).toBe(true);
        expect(isPublicIPv4('172.15.0.1')).toBe(true);
        expect(isPublicIPv4('172.32.0.1')).toBe(true);
    });
    it('IPv4: rechaza link-local, IETF/TEST-NET y benchmark (el cloud metadata 169.254.169.254 nunca)', () => {
        for (const ip of ['169.254.169.254', '192.0.0.1', '192.0.2.1', '198.18.0.1',
            '198.19.255.1', '198.51.100.1', '203.0.113.1']) {
            expect(isPublicIPv4(ip)).toBe(false);
        }
        expect(isPublicIPv4('192.1.0.1')).toBe(true);
    });
    it('IPv6: rechaza unspecified, loopback, link-local, ULA y multicast; solo unicast global 2000::/3', () => {
        for (const ip of ['::', '::1', 'fe80::1', 'fe90::1', 'fc00::1', 'fd12::1', 'ff02::1', '1::1']) {
            expect(isPublicIPv6(ip)).toBe(false);
        }
        expect(isPublicIPv6('2606:4700:4700::1111')).toBe(true);
        // Mayusculas se aceptan (se normaliza a minusculas).
        expect(isPublicIPv6('2606:4700:4700::1111'.toUpperCase())).toBe(true);
    });
    it('IPv6 traducciones: la IPv4 incrustada manda; la forma hexadecimal opaca se rechaza', () => {
        expect(isPublicIPv6('::ffff:8.8.8.8')).toBe(true);
        expect(isPublicIPv6('::ffff:192.168.1.1')).toBe(false);
        expect(isPublicIPv6('::ffff:808:808')).toBe(false);
        expect(isPublicIPv6('64:ff9b::8.8.8.8')).toBe(true);
        expect(isPublicIPv6('64:ff9b::10.0.0.1')).toBe(false);
        expect(isPublicIPv6('64:ff9b::808:808')).toBe(false);
        // 6to4 / Teredo / documentacion: opacos o no enrutables.
        expect(isPublicIPv6('2002:808:808::')).toBe(false);
        expect(isPublicIPv6('2001::1')).toBe(false);
        expect(isPublicIPv6('2001:0:4136:e378::')).toBe(false);
        expect(isPublicIPv6('2001:db8::1')).toBe(false);
    });
    it('isPublicIp: con ":" decide por IPv6, sin ":" por IPv4', () => {
        expect(isPublicIp('8.8.8.8')).toBe(true);
        expect(isPublicIp('192.168.0.1')).toBe(false);
        expect(isPublicIp('::ffff:8.8.8.8')).toBe(true);
        expect(isPublicIp('::1')).toBe(false);
    });
});

describe('plan/target-totals: cada dimension describe la misma cartera, no capital adicional', () => {
    it('totales <= 100 % en todas las dimensiones: null', () => {
        expect(overallocatedDimension([])).toBeNull();
        expect(overallocatedDimension([
            { kind: 'ticker', target_pct: 60 }, { kind: 'ticker', target_pct: 40 },
            { kind: 'sector', target_pct: 100 },
        ])).toBeNull();
        // Exactamente 100 no es sobreasignacion (ni con error de coma flotante).
        expect(overallocatedDimension([{ kind: 'sector', target_pct: 100 + 1e-10 }])).toBeNull();
    });
    it('una dimension por encima del 100 %: devuelve {kind, total} de la primera en orden ticker/sector/asset_class', () => {
        expect(overallocatedDimension([
            { kind: 'ticker', target_pct: 101 },
        ])).toEqual({ kind: 'ticker', total: 101 });
        // Dos dimensiones pasadas: la primera del orden gana.
        const res = overallocatedDimension([
            { kind: 'sector', target_pct: 80 }, { kind: 'sector', target_pct: 30 },
            { kind: 'ticker', target_pct: 150 },
        ]);
        expect(res).toEqual({ kind: 'ticker', total: 150 });
        expect(overallocatedDimension([{ kind: 'asset_class', target_pct: 101 }]))
            .toEqual({ kind: 'asset_class', total: 101 });
    });
});

describe('market/quote-metrics: metadatos de la cotizacion saneada (Finnhub), nunca de la serie de velas', () => {
    const absent = { open: null, high: null, low: null, previousClose: null, source: null, timestamp: null };
    it('sin cotizacion utilizable o sin fuente Finnhub: todo ausente', () => {
        expect(datedQuoteMetrics(null, true)).toEqual(absent);
        expect(datedQuoteMetrics({ source: 'Finnhub', t: 1, o: 2 }, false)).toEqual(absent);
        expect(datedQuoteMetrics({ source: 'Yahoo Finance', t: 1, o: 2 }, true)).toEqual(absent);
        expect(datedQuoteMetrics({}, true)).toEqual(absent);
    });
    it('timestamp invalido (ausente, no finito, <= 0): todo ausente', () => {
        for (const t of [undefined, null, 0, -5, Number.NaN, Number.POSITIVE_INFINITY] as const) {
            expect(datedQuoteMetrics({ source: 'Finnhub', t: t as number, o: 2 }, true)).toEqual(absent);
        }
    });
    it('valida: precios solo si > 0 y finitos; previousClose nunca toma la fecha actual', () => {
        expect(datedQuoteMetrics({ source: 'Finnhub', t: 1700000000, o: 10, h: 0, l: -1, pc: 9 }, true)).toEqual({
            open: 10, high: null, low: null, previousClose: null, source: 'Finnhub', timestamp: 1700000000,
        });
        expect(datedQuoteMetrics({ source: 'Finnhub', t: 5, o: Number.NaN }, true)).toMatchObject({ open: null });
    });
});

describe('alerts/delivery-labels: valor interno traducido; uno desconocido se muestra crudo', () => {
    const ti = (key: string) => `#${key}`;
    it('canales y estados conocidos traducen por su clave i18n', () => {
        expect(etiquetaCanal('in_app', ti)).toBe('#alerts.deliveryLabels.channel.inApp');
        expect(etiquetaCanal('email', ti)).toBe('#alerts.deliveryLabels.channel.email');
        expect(etiquetaCanal('telegram', ti)).toBe('#alerts.deliveryLabels.channel.telegram');
        expect(etiquetaCanal('push', ti)).toBe('#alerts.deliveryLabels.channel.push');
        expect(etiquetaEstadoEntrega('delivered', ti)).toBe('#alerts.deliveryLabels.status.delivered');
        expect(etiquetaEstadoEntrega('failed', ti)).toBe('#alerts.deliveryLabels.status.failed');
        expect(etiquetaEstadoEntrega('pending', ti)).toBe('#alerts.deliveryLabels.status.pending');
        expect(etiquetaEstadoEntrega('skipped', ti)).toBe('#alerts.deliveryLabels.status.skipped');
        expect(etiquetaEstadoEntrega('sin registro', ti)).toBe('#alerts.deliveryLabels.status.none');
    });
    it('valor desconocido: se devuelve crudo (visible y honesto, nunca inventado)', () => {
        expect(etiquetaCanal('paloma-mensajera', ti)).toBe('paloma-mensajera');
        expect(etiquetaEstadoEntrega('extraviada', ti)).toBe('extraviada');
    });
    it('por defecto usa el español de referencia', () => {
        expect(etiquetaCanal('in_app')).toBe('en la app');
        expect(etiquetaCanal('email')).toBe('correo');
        expect(etiquetaEstadoEntrega('delivered')).toBe('entregada');
        expect(etiquetaEstadoEntrega('sin registro')).toBe('sin registro de entrega');
    });
});

describe('access-request-notify: true solo si el correo SALIO', () => {
    const req = { name: 'A', email: 'a@b.c', reason: 'x' } as never;
    beforeEach(() => {
        vi.clearAllMocks();
        notifyMocks.createSmtpTransport.mockReturnValue({ sendMail: notifyMocks.sendMail });
    });
    afterEach(() => vi.restoreAllMocks());
    it('sin destino o sin credencial SMTP: false y ni siquiera se crea transporte', async () => {
        notifyMocks.notifyTarget.mockReturnValue(null);
        notifyMocks.smtpConfig.mockReturnValue({ from: 'f@x.y' });
        expect(await notifyAccessRequest(req, 3)).toBe(false);
        notifyMocks.notifyTarget.mockReturnValue('admin@x.y');
        notifyMocks.smtpConfig.mockReturnValue(null);
        expect(await notifyAccessRequest(req, 3)).toBe(false);
        expect(notifyMocks.createSmtpTransport).not.toHaveBeenCalled();
    });
    it('envio correcto: true, con from del SMTP y replyTo del solicitante', async () => {
        notifyMocks.notifyTarget.mockReturnValue('admin@x.y');
        notifyMocks.smtpConfig.mockReturnValue({ from: 'bot@x.y' });
        expect(await notifyAccessRequest(req, 7)).toBe(true);
        expect(notifyMocks.buildNotification).toHaveBeenCalledWith(req, 7);
        expect(notifyMocks.sendMail).toHaveBeenCalledWith({
            from: 'bot@x.y', to: 'admin@x.y', replyTo: 'a@b.c', subject: 'S', text: 'T',
        });
    });
    it('fallo del servidor de correo: false (y se registra el error)', async () => {
        notifyMocks.notifyTarget.mockReturnValue('admin@x.y');
        notifyMocks.smtpConfig.mockReturnValue({ from: 'bot@x.y' });
        const spy = vi.spyOn(console, 'error').mockImplementation(() => {});
        notifyMocks.sendMail.mockRejectedValueOnce(new Error('SMTP caido'));
        expect(await notifyAccessRequest(req, 1)).toBe(false);
        expect(spy).toHaveBeenCalledOnce();
        // Rechazo que no es Error: tambien false.
        notifyMocks.sendMail.mockRejectedValueOnce('caida rara');
        expect(await notifyAccessRequest(req, 1)).toBe(false);
    });
});

describe('better-auth/account-residue: borra el residuo de una cuenta eliminada', () => {
    const db = () => {
        const calls: { collection: string; filter: Record<string, unknown> }[] = [];
        const handle: MongoDbLike = {
            collection: (name: string) => ({
                deleteMany: async (filter: Record<string, unknown>) => { calls.push({ collection: name, filter }); },
            }),
        };
        return { calls, handle };
    };
    it('con email: twoFactor por userId y verification por id O email (escapado, minusculas)', async () => {
        const { calls, handle } = db();
        await deleteAuthAccountResidue(handle, { id: 'u1', email: ' Foo+Bar@Example.COM ' });
        expect(calls).toHaveLength(2);
        const two = calls.find((c) => c.collection === 'twoFactor');
        const ver = calls.find((c) => c.collection === 'verification');
        expect(two?.filter).toEqual({ userId: 'u1' });
        const or = ver?.filter.$or as Record<string, unknown>[];
        expect(or).toHaveLength(2);
        expect(or[0]).toEqual({ value: 'u1' });
        // Recortado, en minusculas y con el "+" escapado para la regex.
        expect(or[1]).toEqual({ identifier: { $regex: 'foo\\+bar@example\\.com', $options: 'i' } });
    });
    it('sin email: la verificacion solo busca por id de usuario', async () => {
        const { calls, handle } = db();
        await deleteAuthAccountResidue(handle, { id: 'u2' });
        const ver = calls.find((c) => c.collection === 'verification');
        expect(ver?.filter).toEqual({ $or: [{ value: 'u2' }] });
        // Email de solo espacios cuenta como ausente.
        const { calls: calls2, handle: handle2 } = db();
        await deleteAuthAccountResidue(handle2, { id: 'u3', email: '   ' });
        expect(calls2.find((c) => c.collection === 'verification')?.filter).toEqual({ $or: [{ value: 'u3' }] });
    });
});
