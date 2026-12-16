'use client';

import Link from 'next/link';
import { useCallback, useEffect, useState } from 'react';

import { useFormat, useT } from '@/lib/i18n/client';
import {
    API_KEY_SCOPES,
    DEFAULT_API_KEY_SCOPES,
    type ApiKeyInfo,
    type ApiKeyScope,
    type ApiKeysList,
    type CreatedApiKey,
} from '@/lib/settings/api-keys';

/**
 * Claves de la API pública v1: crear (el secreto se enseña una sola vez),
 * listar con scopes/último uso y revocar. La cartera solo entra si se marca
 * su scope a propósito.
 */
export default function ApiKeysForm() {
    const t = useT();
    const fmt = useFormat();
    const [keys, setKeys] = useState<ApiKeyInfo[] | null>(null);
    const [name, setName] = useState('');
    const [scopes, setScopes] = useState<ApiKeyScope[]>(DEFAULT_API_KEY_SCOPES);
    const [expiresInDays, setExpiresInDays] = useState<string>('');
    const [rateLimit, setRateLimit] = useState<string>('60');
    const [secret, setSecret] = useState<string | null>(null);
    const [copied, setCopied] = useState(false);
    const [busy, setBusy] = useState(false);
    const [error, setError] = useState<string | null>(null);

    const load = useCallback(async () => {
        try {
            const response = await fetch('/api/settings/api-keys', { cache: 'no-store' });
            if (!response.ok) throw new Error(String(response.status));
            const data = (await response.json()) as ApiKeysList;
            setKeys(data.keys);
        } catch {
            setError(t('settings.apiKeys.loadError'));
        }
    }, [t]);

    useEffect(() => {
        void load();
    }, [load]);

    async function create(event: React.FormEvent) {
        event.preventDefault();
        setBusy(true);
        setError(null);
        setSecret(null);
        try {
            const response = await fetch('/api/settings/api-keys', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    name: name.trim(),
                    scopes,
                    expires_in_days: expiresInDays ? Number(expiresInDays) : null,
                    rate_limit_per_minute: rateLimit ? Number(rateLimit) : null,
                }),
            });
            const data = (await response.json().catch(() => null)) as
                | CreatedApiKey
                | { error?: { message?: string } }
                | null;
            if (!response.ok || !data || !('secret' in data)) {
                throw new Error(
                    (data && 'error' in data && data.error?.message) ||
                        t('settings.apiKeys.createError'),
                );
            }
            setSecret(data.secret);
            setCopied(false);
            setName('');
            await load();
        } catch (cause) {
            setError(cause instanceof Error ? cause.message : t('settings.apiKeys.createError'));
        } finally {
            setBusy(false);
        }
    }

    async function revoke(id: number) {
        setBusy(true);
        setError(null);
        try {
            const response = await fetch(`/api/settings/api-keys/${id}`, {
                method: 'DELETE',
            });
            if (!response.ok) throw new Error(t('settings.apiKeys.revokeError'));
            await load();
        } catch (cause) {
            setError(cause instanceof Error ? cause.message : t('settings.apiKeys.revokeError'));
        } finally {
            setBusy(false);
        }
    }

    const scopeLabels: Record<ApiKeyScope, string> = {
        'research:read': t('settings.apiKeys.scopes.research'),
        'valuation:read': t('settings.apiKeys.scopes.valuation'),
        'thesis:read': t('settings.apiKeys.scopes.thesis'),
        'portfolio:read': t('settings.apiKeys.scopes.portfolio'),
        'watchlist:read': t('settings.apiKeys.scopes.watchlist'),
        'screener:read': t('settings.apiKeys.scopes.screener'),
        'community:read': t('settings.apiKeys.scopes.community'),
    };

    return (
        <div className="flex flex-col gap-5">
            <p className="text-base leading-relaxed text-gray-400">
                {t('settings.apiKeys.description')}{' '}
                <Link href="/developers" className="font-medium text-teal-300 underline underline-offset-4">
                    {t('settings.apiKeys.docsLink')}
                </Link>
            </p>

            {secret ? (
                <div role="alert" className="rounded-xl border border-teal-500/40 bg-teal-400/10 p-4">
                    <p className="text-base font-medium text-gray-100">
                        {t('settings.apiKeys.secretOnce')}
                    </p>
                    <div className="mt-2 flex flex-wrap items-center gap-2">
                        <code className="min-w-0 flex-1 break-all rounded-lg bg-surface-1 px-3 py-2 text-sm text-gray-100">
                            {secret}
                        </code>
                        <button
                            type="button"
                            className="min-h-11 rounded-lg border border-gray-700 px-3 text-sm font-medium text-gray-100 hover:border-teal-500/50"
                            onClick={async () => {
                                try {
                                    await navigator.clipboard.writeText(secret);
                                    setCopied(true);
                                } catch {
                                    setCopied(false);
                                }
                            }}
                        >
                            {copied ? t('settings.apiKeys.copied') : t('settings.apiKeys.copy')}
                        </button>
                    </div>
                </div>
            ) : null}

            {error ? (
                <p role="alert" className="rounded-lg border border-red-400/40 bg-red-400/10 p-3 text-base text-red-200">
                    {error}
                </p>
            ) : null}

            <form onSubmit={create} className="flex flex-col gap-4">
                <div>
                    <label htmlFor="api-key-name" className="text-base font-medium text-gray-100">
                        {t('settings.apiKeys.name')}
                    </label>
                    <input
                        id="api-key-name"
                        value={name}
                        onChange={(event) => setName(event.target.value)}
                        placeholder={t('settings.apiKeys.namePlaceholder')}
                        maxLength={120}
                        required
                        className="mt-1 min-h-11 w-full rounded-lg border border-gray-700 bg-surface-1 px-3 text-base text-gray-100 focus-visible:outline-2 focus-visible:outline-teal-300"
                    />
                </div>
                <fieldset>
                    <legend className="text-base font-medium text-gray-100">
                        {t('settings.apiKeys.scopesTitle')}
                    </legend>
                    <div className="mt-2 grid gap-2 sm:grid-cols-2">
                        {API_KEY_SCOPES.map((scope) => (
                            <label key={scope} className="flex min-h-11 items-center gap-2 rounded-lg border border-gray-700/70 px-3 text-base text-gray-200">
                                <input
                                    type="checkbox"
                                    checked={scopes.includes(scope)}
                                    onChange={(event) =>
                                        setScopes((current) =>
                                            event.target.checked
                                                ? [...current, scope]
                                                : current.filter((s) => s !== scope),
                                        )
                                    }
                                    className="h-5 w-5 accent-teal-400"
                                />
                                <span>
                                    {scopeLabels[scope]}{' '}
                                    <code className="text-sm text-gray-400">{scope}</code>
                                </span>
                            </label>
                        ))}
                    </div>
                </fieldset>
                <div>
                    <label htmlFor="api-key-rate-limit" className="text-base font-medium text-gray-100">
                        {t('settings.apiKeys.rateLimitLabel')}
                    </label>
                    <input
                        id="api-key-rate-limit"
                        type="number"
                        inputMode="numeric"
                        min={1}
                        max={120}
                        value={rateLimit}
                        onChange={(event) => setRateLimit(event.target.value)}
                        aria-describedby="api-key-rate-limit-hint"
                        className="mt-1 min-h-11 w-full rounded-lg border border-gray-700 bg-surface-1 px-3 text-base text-gray-100 focus-visible:outline-2 focus-visible:outline-teal-300"
                    />
                    <p id="api-key-rate-limit-hint" className="mt-1 text-sm text-gray-400">{t('settings.apiKeys.rateLimitHint')}</p>
                </div>
                <div>
                    <label htmlFor="api-key-expiry" className="text-base font-medium text-gray-100">
                        {t('settings.apiKeys.expiry')}
                    </label>
                    <select
                        id="api-key-expiry"
                        value={expiresInDays}
                        onChange={(event) => setExpiresInDays(event.target.value)}
                        className="mt-1 min-h-11 w-full rounded-lg border border-gray-700 bg-surface-1 px-3 text-base text-gray-100 focus-visible:outline-2 focus-visible:outline-teal-300"
                    >
                        <option value="">{t('settings.apiKeys.expiryNever')}</option>
                        <option value="30">{t('settings.apiKeys.expiry30')}</option>
                        <option value="90">{t('settings.apiKeys.expiry90')}</option>
                        <option value="365">{t('settings.apiKeys.expiry365')}</option>
                    </select>
                </div>
                <button
                    type="submit"
                    disabled={busy || !name.trim() || scopes.length === 0}
                    className="min-h-11 self-start rounded-lg bg-teal-500 px-4 text-base font-semibold text-gray-950 disabled:opacity-50"
                >
                    {t('settings.apiKeys.create')}
                </button>
            </form>

            <div>
                <h3 className="text-base font-semibold text-gray-100">
                    {t('settings.apiKeys.yourKeys')}
                </h3>
                {keys === null ? (
                    <p className="mt-2 text-base text-gray-400">{t('settings.apiKeys.loading')}</p>
                ) : keys.length === 0 ? (
                    <p className="mt-2 text-base text-gray-400">{t('settings.apiKeys.empty')}</p>
                ) : (
                    <ul className="mt-3 flex flex-col gap-3">
                        {keys.map((key) => (
                            <li key={key.id} className="rounded-xl border border-gray-700/70 p-4">
                                <div className="flex flex-wrap items-center justify-between gap-2">
                                    <p className="text-base font-medium text-gray-100">
                                        {key.name}{' '}
                                        <code className="text-sm text-gray-400">{key.prefix}…</code>
                                    </p>
                                    {key.active ? (
                                        <button
                                            type="button"
                                            disabled={busy}
                                            onClick={() => revoke(key.id)}
                                            className="min-h-11 rounded-lg border border-gray-700 px-3 text-sm font-medium text-gray-100 hover:border-red-400/60 hover:text-red-200 disabled:opacity-50"
                                        >
                                            {t('settings.apiKeys.revoke')}
                                        </button>
                                    ) : (
                                        <span className="text-sm text-gray-400">
                                            {key.revoked_at
                                                ? t('settings.apiKeys.revoked')
                                                : t('settings.apiKeys.expired')}
                                        </span>
                                    )}
                                </div>
                                <p className="mt-1 text-sm leading-relaxed text-gray-400">
                                    {key.scopes.join(' · ')} ·{' '}
                                    {t('settings.apiKeys.rateLimit', {
                                        limit: key.rate_limit_per_minute,
                                    })}
                                    {key.last_used_at
                                        ? ` · ${t('settings.apiKeys.lastUsed', {
                                              date: fmt.formatUserDateTime(key.last_used_at, {
                                                  day: 'numeric', month: 'short', year: 'numeric',
                                              }),
                                          })}`
                                        : ` · ${t('settings.apiKeys.neverUsed')}`}
                                    {key.expires_at
                                        ? ` · ${t('settings.apiKeys.expires', {
                                              date: fmt.formatUserDateTime(key.expires_at, {
                                                  day: 'numeric', month: 'short', year: 'numeric',
                                              }),
                                          })}`
                                        : ''}
                                </p>
                            </li>
                        ))}
                    </ul>
                )}
            </div>
        </div>
    );
}
