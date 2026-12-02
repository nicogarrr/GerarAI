'use server';

import { cachedFetch } from '@/lib/cache/memoryTTL';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { jsonBody, researchRequest } from '@/lib/research/client';
import { AppError, ValidationError } from '@/lib/types/errors';
import { PUSH_EVENT_TYPES, type PushEventType } from '@/lib/alerts/push-event-types';
import type { components } from '@/lib/research/openapi.generated';

export type TelegramStatus = components['schemas']['AlertsTelegramStatusOut'];
export type TelegramLinkStart = components['schemas']['LinkStartOut'];
export type TelegramLinkStatus = components['schemas']['LinkStatusOut'];
export type TelegramLinkConfirm = components['schemas']['LinkConfirmOut'];
export type TelegramSubscription = components['schemas']['TelegramSubscriptionOut'];

export type TelegramStartResult =
    | { ok: true; link: TelegramLinkStart }
    | { ok: false; reason: 'session' | 'error' };

export type TelegramConfirmResult =
    | { ok: true; link: TelegramLinkConfirm }
    | { ok: false; reason: 'session' | 'expired' | 'mismatch' | 'error' };

function positiveChallengeId(value: number): number {
    if (!Number.isInteger(value) || value <= 0) {
        throw new ValidationError('Vinculación no válida', 'challengeId');
    }
    return value;
}

function isSessionError(error: unknown): boolean {
    return error instanceof AppError && error.code === 'AUTH_ERROR';
}

/** GET /api/alerts/telegram-status — presencia de config y nombre público del bot. */
export async function getTelegramStatus(): Promise<TelegramStatus> {
    // La caché vive en memoria del servidor Next: la clave lleva el usuario.
    const { id } = await requireAuthenticatedUser();
    return cachedFetch(
        `alerts:user:${id}:telegram-status`,
        () => researchRequest<TelegramStatus>('/api/alerts/telegram-status'),
        30,
    );
}

/** POST /api/alerts/telegram-link — crea el reto y devuelve el comando /link. */
export async function startTelegramLink(): Promise<TelegramStartResult> {
    try {
        await requireAuthenticatedUser();
        const link = await researchRequest<TelegramLinkStart>('/api/alerts/telegram-link', {
            method: 'POST',
        });
        return { ok: true, link };
    } catch (error) {
        return { ok: false, reason: isSessionError(error) ? 'session' : 'error' };
    }
}

/** GET /api/alerts/telegram-link/{id} — ¿el bot ya recibió el chat? */
export async function getTelegramLinkStatus(challengeId: number): Promise<TelegramLinkStatus> {
    await requireAuthenticatedUser();
    return researchRequest<TelegramLinkStatus>(
        `/api/alerts/telegram-link/${positiveChallengeId(challengeId)}`,
    );
}

/** POST /api/alerts/telegram-link/{id}/confirm — cierra el enlace con el chat probado. */
export async function confirmTelegramLink(
    challengeId: number,
    chatId: string,
): Promise<TelegramConfirmResult> {
    if (!/^[1-9][0-9]{0,19}$/.test(chatId)) {
        return { ok: false, reason: 'mismatch' };
    }
    try {
        await requireAuthenticatedUser();
        const link = await researchRequest<TelegramLinkConfirm>(
            `/api/alerts/telegram-link/${positiveChallengeId(challengeId)}/confirm`,
            { method: 'POST', body: jsonBody({ chat_id: chatId }) },
        );
        return { ok: true, link };
    } catch (error) {
        if (isSessionError(error)) return { ok: false, reason: 'session' };
        if (error instanceof AppError && error.statusCode === 409) {
            return { ok: false, reason: 'expired' };
        }
        if (error instanceof AppError && error.statusCode === 403) {
            return { ok: false, reason: 'mismatch' };
        }
        return { ok: false, reason: 'error' };
    }
}

/** GET /api/alerts/telegram-subscriptions — estado de suscripción por tipo y chat vinculado. */
export async function getTelegramSubscriptions(): Promise<TelegramSubscription[]> {
    await requireAuthenticatedUser();
    return researchRequest<TelegramSubscription[]>('/api/alerts/telegram-subscriptions');
}

/** PUT /api/alerts/telegram-subscriptions/{event_type} — activa o apaga un tipo en Telegram. */
export async function setTelegramSubscription(
    eventType: PushEventType,
    enabled: boolean,
    chatId: string,
): Promise<TelegramSubscription> {
    await requireAuthenticatedUser();
    if (!(PUSH_EVENT_TYPES as readonly string[]).includes(eventType)) {
        throw new Error('Tipo de aviso no válido');
    }
    if (!/^[1-9][0-9]{0,19}$/.test(chatId)) {
        throw new ValidationError('Chat de Telegram no válido', 'chatId');
    }
    return researchRequest<TelegramSubscription>(
        `/api/alerts/telegram-subscriptions/${encodeURIComponent(eventType)}`,
        {
            method: 'PUT',
            body: jsonBody({ enabled, chat_id: chatId }),
        },
    );
}
