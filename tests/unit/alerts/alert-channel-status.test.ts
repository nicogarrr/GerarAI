import { describe, expect, it } from 'vitest';

import type { EmailAlertStatus } from '@/lib/actions/email-alerts.actions';
import type { PushStatus } from '@/lib/actions/push.actions';
import type { TelegramStatus, TelegramSubscription } from '@/lib/actions/telegram.actions';
import type { DeliveryChannelsData } from '@/lib/alerts/delivery-channels-fetch';
import { inactiveChannelReasons, rulesChannelScope, summarizeAlertChannels } from '@/lib/alerts/channel-status';

const telegramConfigured: TelegramStatus = {
    configured: true,
    enabled: true,
    has_bot_token: true,
    has_chat_id: true,
    bot_username: 'gerarai_bot',
};

const telegramOff: TelegramStatus = {
    configured: false,
    enabled: false,
    has_bot_token: false,
    has_chat_id: false,
    bot_username: null,
};

function delivery(overrides: Partial<DeliveryChannelsData>): DeliveryChannelsData {
    return {
        telegramSubs: [],
        emailStatus: null,
        pushStatus: null,
        ...overrides,
    };
}

function telegramSub(event_type: TelegramSubscription['event_type'], enabled: boolean, chat_id = '123'): TelegramSubscription {
    return { chat_id, enabled, event_type };
}

function emailStatus(overrides: Partial<EmailAlertStatus>): EmailAlertStatus {
    return {
        email: 'nico@example.com',
        smtp: true,
        preferences: [{ event_type: 'price_alert', enabled: true }],
        ...overrides,
    };
}

function pushStatus(overrides: Partial<PushStatus>): PushStatus {
    return {
        enabled: true,
        public_key: 'key',
        devices: 1,
        preferences: [{ event_type: 'price_alert', enabled: true }],
        ...overrides,
    };
}

describe('summarizeAlertChannels', () => {
    it('todo activo: los tres canales externos entregan', () => {
        const summary = summarizeAlertChannels(
            telegramConfigured,
            delivery({
                telegramSubs: [telegramSub('price_alert', true)],
                emailStatus: emailStatus({}),
                pushStatus: pushStatus({}),
            }),
            'price_above',
        );
        expect(summary.inApp.state).toBe('on');
        expect(summary.telegram.state).toBe('on');
        expect(summary.email.state).toBe('on');
        expect(summary.email.email).toBe('nico@example.com');
        expect(summary.push.state).toBe('on');
        expect(summary.hasActiveOutbound).toBe(true);
        expect(summary.allKnown).toBe(true);
        expect(summary.typeOnlyApp).toBe(false);
    });

    it('nada activo: cada canal dice su motivo real y no hay salida', () => {
        const summary = summarizeAlertChannels(
            telegramOff,
            delivery({
                telegramSubs: [],
                emailStatus: emailStatus({ smtp: false }),
                pushStatus: pushStatus({ devices: 0 }),
            }),
            'price_below',
        );
        expect(summary.telegram).toMatchObject({ state: 'off', reason: 'server' });
        expect(summary.email).toMatchObject({ state: 'off', reason: 'server' });
        expect(summary.push).toMatchObject({ state: 'off', reason: 'devices' });
        expect(summary.hasActiveOutbound).toBe(false);
        expect(summary.allKnown).toBe(true);
    });

    it('Telegram sin vincular y opt-ins apagados: motivos distintos por canal', () => {
        const summary = summarizeAlertChannels(
            telegramConfigured,
            delivery({
                telegramSubs: [],
                emailStatus: emailStatus({
                    preferences: [{ event_type: 'price_alert', enabled: false }],
                }),
                pushStatus: pushStatus({
                    preferences: [{ event_type: 'price_alert', enabled: false }],
                }),
            }),
            'price_change',
        );
        expect(summary.telegram).toMatchObject({ state: 'off', reason: 'unlinked' });
        expect(summary.email).toMatchObject({ state: 'off', reason: 'disabled' });
        expect(summary.push).toMatchObject({ state: 'off', reason: 'disabled' });
        expect(summary.hasActiveOutbound).toBe(false);
    });

    it('chat vinculado pero sin consentimiento para price_alert: Telegram apagado', () => {
        const summary = summarizeAlertChannels(
            telegramConfigured,
            delivery({
                telegramSubs: [telegramSub('daily_digest', true)],
                emailStatus: emailStatus({}),
                pushStatus: pushStatus({}),
            }),
            'price_above',
        );
        expect(summary.telegram).toMatchObject({ state: 'off', reason: 'disabled' });
        expect(summary.hasActiveOutbound).toBe(true);
    });

    it('sin datos no se afirma nada: unknown y sin bloqueo por desconocimiento', () => {
        const summary = summarizeAlertChannels(null, null, 'price_above');
        expect(summary.telegram.state).toBe('unknown');
        expect(summary.email.state).toBe('unknown');
        expect(summary.push.state).toBe('unknown');
        expect(summary.allKnown).toBe(false);
        expect(summary.hasActiveOutbound).toBe(false);
    });

    it('suscripciones de Telegram sin leer: unknown, no «sin vincular»', () => {
        const summary = summarizeAlertChannels(
            telegramConfigured,
            delivery({
                telegramSubs: null,
                emailStatus: emailStatus({}),
                pushStatus: pushStatus({}),
            }),
            'price_above',
        );
        expect(summary.telegram.state).toBe('unknown');
        expect(summary.allKnown).toBe(false);
        expect(summary.hasActiveOutbound).toBe(true);
    });

    it('noticias y resultados: solo en la app por diseño, nunca por falta de configuración', () => {
        for (const type of ['news', 'earnings'] as const) {
            const summary = summarizeAlertChannels(
                telegramConfigured,
                delivery({
                    telegramSubs: [telegramSub('price_alert', true)],
                    emailStatus: emailStatus({}),
                    pushStatus: pushStatus({}),
                }),
                type,
            );
            expect(summary.typeOnlyApp).toBe(true);
            expect(summary.telegram).toMatchObject({ state: 'off', reason: 'typeOnlyApp' });
            expect(summary.email).toMatchObject({ state: 'off', reason: 'typeOnlyApp' });
            expect(summary.push).toMatchObject({ state: 'off', reason: 'typeOnlyApp' });
            expect(summary.hasActiveOutbound).toBe(false);
        }
    });

    it('correo sin dirección vinculada: unbound, no server', () => {
        const summary = summarizeAlertChannels(
            telegramConfigured,
            delivery({
                telegramSubs: [telegramSub('price_alert', true)],
                emailStatus: emailStatus({ email: null }),
                pushStatus: pushStatus({}),
            }),
            'price_above',
        );
        expect(summary.email).toMatchObject({ state: 'off', reason: 'unbound' });
    });

    it('los tres canales apagados por el servidor: allServerOff lo distingue de lo activable por el usuario', () => {
        const serverOff = summarizeAlertChannels(
            telegramOff,
            delivery({
                telegramSubs: [],
                emailStatus: emailStatus({ smtp: false }),
                pushStatus: pushStatus({ enabled: false, public_key: null, devices: 0, preferences: [] }),
            }),
            'price_above',
        );
        expect(serverOff.hasActiveOutbound).toBe(false);
        expect(serverOff.allKnown).toBe(true);
        expect(serverOff.allServerOff).toBe(true);

        // Telegram sin vincular es activable por el usuario: ya no es «todo servidor».
        const actionable = summarizeAlertChannels(
            telegramConfigured,
            delivery({
                telegramSubs: [],
                emailStatus: emailStatus({ smtp: false }),
                pushStatus: pushStatus({ enabled: false, public_key: null, devices: 0, preferences: [] }),
            }),
            'price_above',
        );
        expect(actionable.telegram).toMatchObject({ state: 'off', reason: 'unlinked' });
        expect(actionable.allServerOff).toBe(false);

        // Un canal degradado (sin dato) es «desconocido», nunca «servidor».
        const degraded = summarizeAlertChannels(
            telegramOff,
            delivery({
                telegramSubs: [],
                emailStatus: null,
                pushStatus: pushStatus({ enabled: false, public_key: null, devices: 0, preferences: [] }),
            }),
            'price_above',
        );
        expect(degraded.allServerOff).toBe(false);

        // Un campo ausente o malformado (undefined) tampoco es «servidor»:
        // solo un false explícito en los tres canales cuenta.
        const malformed = summarizeAlertChannels(
            telegramOff,
            delivery({
                telegramSubs: [],
                emailStatus: { email: 'nico@example.com', preferences: [] } as unknown as EmailAlertStatus,
                pushStatus: { public_key: 'k', devices: 1, preferences: [] } as unknown as PushStatus,
            }),
            'price_above',
        );
        expect(malformed.allServerOff).toBe(false);
    });
});

describe('inactiveChannelReasons: motivo exacto por canal (c7)', () => {
    it('sin ningún canal activo lista los tres motivos, sin fingir activación', () => {
        const summary = summarizeAlertChannels(telegramOff, delivery({
            emailStatus: emailStatus({ smtp: false }),
            pushStatus: pushStatus({ enabled: false, devices: 0 }),
        }), 'price_above');
        expect(summary.hasActiveOutbound).toBe(false);
        // Apagado en el servidor: motivo exacto y ningún paso fingido
        // para el usuario (lo configura el administrador).
        expect(inactiveChannelReasons(summary)).toEqual([
            { channel: 'telegram', reason: 'server', labelKey: 'alerts.form.channelTelegramServerOff', step: null },
            { channel: 'email', reason: 'server', labelKey: 'alerts.email.serverOff', step: null },
            { channel: 'push', reason: 'server', labelKey: 'alerts.push.serverOff', step: null },
        ]);
    });

    it('un canal activo no se lista; los demás dicen su motivo', () => {
        const summary = summarizeAlertChannels(telegramConfigured, delivery({
            telegramSubs: [telegramSub('price_alert', true)],
            emailStatus: emailStatus({ preferences: [] }),
            pushStatus: pushStatus({ devices: 0 }),
        }), 'price_above');
        expect(inactiveChannelReasons(summary).map((entry) => entry.channel)).toEqual(['email', 'push']);
        expect(inactiveChannelReasons(summary).map((entry) => entry.reason)).toEqual(['disabled', 'devices']);
        expect(inactiveChannelReasons(summary).map((entry) => entry.step)).toEqual([
            { labelKey: 'alerts.form.channelStepEnable', href: '#canales-entrega' },
            { labelKey: 'alerts.push.enable', href: '#canales-entrega' },
        ]);
    });

    it('Telegram sin vincular enlaza a la vinculación existente en Ajustes', () => {
        const summary = summarizeAlertChannels(telegramConfigured, delivery({
            telegramSubs: [],
            emailStatus: emailStatus({ smtp: false }),
            pushStatus: pushStatus({ enabled: false, devices: 0 }),
        }), 'price_above');
        expect(inactiveChannelReasons(summary)[0]).toEqual({
            channel: 'telegram',
            reason: 'unlinked',
            labelKey: 'alerts.form.channelTelegramUnlinked',
            step: { labelKey: 'alerts.deliveryChannels.telegramConnectLink', href: '/settings/conexiones' },
        });
    });

    it('correo sin sesión conocida no inventa paso: el motivo dice recargar', () => {
        const summary = summarizeAlertChannels(telegramConfigured, delivery({
            telegramSubs: [telegramSub('price_alert', true)],
            emailStatus: emailStatus({ email: null }),
            pushStatus: pushStatus({}),
        }), 'price_above');
        expect(inactiveChannelReasons(summary)).toEqual([
            { channel: 'email', reason: 'unbound', labelKey: 'alerts.email.noBinding', step: null },
        ]);
    });
});

describe('rulesChannelScope (aviso según las reglas que hay, no un tipo supuesto)', () => {
    it('solo noticias/resultados: solo en la app, sin mandar a activar canales', () => {
        expect(rulesChannelScope([{ type: 'news' }, { type: 'earnings' }])).toBe('app_only');
    });
    it('precio o tesis: hay evento externo que un canal puede entregar', () => {
        expect(rulesChannelScope([{ type: 'news' }, { type: 'price_below' }])).toBe('external');
        expect(rulesChannelScope([{ type: 'price_above', ruleType: 'thesis_invalidation' }])).toBe('external');
    });
    it('sin reglas no se afirma nada', () => {
        expect(rulesChannelScope([])).toBe('none');
    });
});
