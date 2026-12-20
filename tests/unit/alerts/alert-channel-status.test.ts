import { describe, expect, it } from 'vitest';

import type { EmailAlertStatus } from '@/lib/actions/email-alerts.actions';
import type { PushStatus } from '@/lib/actions/push.actions';
import type { TelegramStatus, TelegramSubscription } from '@/lib/actions/telegram.actions';
import type { DeliveryChannelsData } from '@/lib/alerts/delivery-channels-fetch';
import { inactiveChannelReasons, instanceSetupSteps, ruleChannelSummaries, rulesChannelScope, summarizeAlertChannels } from '@/lib/alerts/channel-status';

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

    it('no exige el chat global para entregar al chat propio con permiso', () => {
        const personal = { ...telegramConfigured, has_chat_id: false, configured: false };
        const data = delivery({
            telegramSubs: [telegramSub('price_alert', true)],
            emailStatus: emailStatus({ smtp: false }),
            pushStatus: pushStatus({ enabled: false, devices: 0 }),
        });
        const summary = summarizeAlertChannels(personal, data, 'price_above');
        expect(summary.telegram).toEqual({ state: 'on', reason: 'on' });
        expect(summary.hasActiveOutbound).toBe(true);
        expect(summary.allServerOff).toBe(false);
        expect(summarizeAlertChannels(personal, data, 'news').telegram.reason).toBe('typeOnlyApp');
        expect(summarizeAlertChannels(personal, { ...data, telegramSubs: [] }, 'price_above').telegram.reason).toBe('unlinked');
        expect(summarizeAlertChannels(personal, { ...data, telegramSubs: null }, 'price_above').telegram.state).toBe('unknown');
        expect(summarizeAlertChannels(personal, delivery({
            telegramSubs: [telegramSub('price_alert', false)],
        }), 'price_above').telegram.reason).toBe('disabled');
    });

    it.each([
        { overview: telegramConfigured, panel: false },
        { overview: telegramConfigured, panel: null },
        { overview: telegramOff, panel: true },
        { overview: null, panel: true },
    ])('no promete Telegram si las lecturas difieren o fallan: %o', ({ overview, panel }) => {
        const summary = summarizeAlertChannels(overview, delivery({
            telegramConfigured: panel,
            telegramSubs: [telegramSub('price_alert', true)],
            emailStatus: emailStatus({ smtp: false }),
            pushStatus: pushStatus({ enabled: false, devices: 0 }),
        }), 'price_change');
        expect(summary.telegram.state).toBe('unknown');
        expect(summary.hasActiveOutbound).toBe(false);
        expect(summary.allServerOff).toBe(false);
    });

    it.each([['-123', '-123'], ['abc', 'abc'], ['123', '456']])(
        'no mezcla el permiso de precio con un vínculo privado inválido o distinto: %s / %s',
        (priceChat, digestChat) => {
            const summary = summarizeAlertChannels(telegramConfigured, delivery({
                telegramSubs: [telegramSub('price_alert', true, priceChat), telegramSub('daily_digest', false, digestChat)],
            }), 'price_change');
            expect(summary.telegram.state).not.toBe('on');
            expect(summary.hasActiveOutbound).toBe(false);
        },
    );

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

describe('inactiveChannelReasons: solo motivos accionables por el usuario', () => {
    it('canales apagados en el servidor no se anuncian', () => {
        const summary = summarizeAlertChannels(telegramOff, delivery({
            emailStatus: emailStatus({ smtp: false }),
            pushStatus: pushStatus({ enabled: false, devices: 0 }),
        }), 'price_above');
        expect(summary.hasActiveOutbound).toBe(false);
        expect(inactiveChannelReasons(summary)).toEqual([]);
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
            { labelKey: 'alerts.form.channelStepEnable', href: '/settings/conexiones#canales-entrega' },
            { labelKey: 'alerts.push.enable', href: '/settings/conexiones#canales-entrega' },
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

    it('correo sin sesión conocida no se anuncia en el aviso de canales', () => {
        const summary = summarizeAlertChannels(telegramConfigured, delivery({
            telegramSubs: [telegramSub('price_alert', true)],
            emailStatus: emailStatus({ email: null }),
            pushStatus: pushStatus({}),
        }), 'price_above');
        expect(inactiveChannelReasons(summary)).toEqual([]);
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

describe('permisos por familia de reglas', () => {
    it('respeta las 64 combinaciones de permisos independientes de precio y tesis en los tres canales', () => {
        const rules = [{ type: 'thesis_invalidation' }, { type: 'price_below' }, { type: 'price_change' }, { type: 'news' }] as const;
        for (let mask = 0; mask < 64; mask++) {
            const enabled = (bit: number) => Boolean(mask & (1 << bit));
            const preferences = (channel: number) => [
                { event_type: 'price_alert' as const, enabled: enabled(channel) },
                { event_type: 'thesis_broken' as const, enabled: enabled(channel + 3) },
            ];
            const profiles = ruleChannelSummaries(rules, telegramConfigured, delivery({
                telegramSubs: preferences(0).map(pref => ({ ...pref, chat_id: '123' })),
                emailStatus: emailStatus({ preferences: preferences(1) }),
                pushStatus: pushStatus({ preferences: preferences(2) }),
            }));
            expect(profiles.map(profile => profile.event)).toEqual(['price_alert', 'thesis_broken']);
            profiles.forEach(({ summary }, index) => {
                expect(summary.allKnown).toBe(true);
                expect([summary.telegram.state, summary.email.state, summary.push.state])
                    .toEqual([0, 1, 2].map(channel => enabled(index * 3 + channel) ? 'on' : 'off'));
            });
        }
    });

    it('no convierte datos malformados en permisos ni los confunde con un canal apagado', () => {
        const summary = summarizeAlertChannels(telegramConfigured, delivery({
            telegramSubs: [telegramSub('thesis_broken', true), telegramSub('thesis_broken', false)],
            emailStatus: { smtp: true, email: 'user@example.invalid' } as EmailAlertStatus,
            pushStatus: pushStatus({ devices: -1, preferences: [{ event_type: 'thesis_broken', enabled: true }] }),
        }), 'thesis_invalidation');
        expect([summary.telegram.state, summary.email.state, summary.push.state]).toEqual(['unknown', 'unknown', 'unknown']);
        expect(summary.hasActiveOutbound).toBe(false);
        expect(summary.allKnown).toBe(false);
    });
});

describe('instanceSetupSteps (qué falta en el servidor, solo para Ajustes)', () => {
    it('con los tres canales apagados en el servidor lista los tres, en orden', () => {
        const steps = instanceSetupSteps(false, delivery({
            emailStatus: emailStatus({ smtp: false }),
            pushStatus: pushStatus({ enabled: false, public_key: null, devices: 0 }),
        }));
        expect(steps.map((step) => step.channel)).toEqual(['telegram', 'email', 'push']);
    });

    it('un canal listo no aparece y el apagado sí (parcial accionable)', () => {
        const steps = instanceSetupSteps(true, delivery({
            emailStatus: emailStatus({ smtp: true }),
            pushStatus: pushStatus({ enabled: false, public_key: null, devices: 0 }),
        }));
        expect(steps).toEqual([
            { channel: 'push', missingKey: 'alerts.deliveryChannels.setupPushMissing' },
        ]);
    });

    it('sin dato no se afirma que falte configuración', () => {
        expect(instanceSetupSteps(null, null)).toEqual([]);
        expect(instanceSetupSteps(undefined, delivery({}))).toEqual([]);
    });

    it('push encendido sin clave pública es configuración incompleta, no listo', () => {
        const steps = instanceSetupSteps(true, delivery({
            emailStatus: emailStatus({}),
            pushStatus: pushStatus({ enabled: true, public_key: null }),
        }));
        expect(steps.map((step) => step.channel)).toEqual(['push']);
    });
});
