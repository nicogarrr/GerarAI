'use client';

import { useRef, useState } from 'react';

import {
    deleteDataProviderKey,
    saveDataProviderKey,
    type DataProviderView,
} from '@/lib/actions/data-providers.actions';
import { useT } from '@/lib/i18n/client';
import type { TranslationKey } from '@/lib/i18n/t';
import { createTranslator } from '@/lib/i18n/translate';
import {
    dataProviderMeta,
    keyFitsProvider,
    looksLikeProviderKeyImport,
    parseProviderKeyImport,
} from '@/lib/settings/data-providers';

/** Traduce solo las notas conocidas del catálogo; conserva las nuevas tal cual. */
const LICENSE_KEYS = [
    'settings.dataProviders.license.fmp',
    'settings.dataProviders.license.finnhub',
    'settings.dataProviders.license.tiingo',
    'settings.dataProviders.license.twelvedata',
] as const;
const translateSpanish = createTranslator('es');

function licenseKeyFor(note: string | null) {
    if (!note) return undefined;
    return LICENSE_KEYS.find((key) => {
        const spanish = translateSpanish(key);
        // La nota de Twelve Data en el catálogo original no lleva tildes.
        const catalogNote = key === 'settings.dataProviders.license.twelvedata'
            ? spanish.normalize('NFD').replace(/\p{M}/gu, '')
            : spanish;
        return catalogNote === note;
    });
}

const WITHOUT_KEY_KEYS: Record<string, TranslationKey> = {
    fred: 'settings.dataProviders.withoutKey.fred',
    eia: 'settings.dataProviders.withoutKey.eia',
    companies_house: 'settings.dataProviders.withoutKey.companiesHouse',
    openfigi: 'settings.dataProviders.withoutKey.openfigi',
    fmp: 'settings.dataProviders.withoutKey.fmp',
    finnhub: 'settings.dataProviders.withoutKey.finnhub',
    tiingo: 'settings.dataProviders.withoutKey.tiingo',
    twelvedata: 'settings.dataProviders.withoutKey.twelvedata',
    alpha_vantage: 'settings.dataProviders.withoutKey.alphaVantage',
};

/**
 * Fuentes personales: clave propia por fuente de datos, guardada cifrada
 * en tu espacio. Guardar no verifica la clave contra el proveedor: el
 * estado honesto es «guardada sin verificar». Cada fuente dice si hoy
 * hay un consumidor que use la clave del espacio, si solo corre a mano
 * o si de momento solo se guarda.
 */
export default function DataProvidersForm({ initial }: { initial: DataProviderView[] }) {
    const t = useT();
    const [providers, setProviders] = useState(initial);
    const [drafts, setDrafts] = useState<Record<string, string>>({});
    const [reviewing, setReviewing] = useState(false);
    const [busy, setBusy] = useState(false);
    const [deletingId, setDeletingId] = useState<string | null>(null);
    const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);
    const [notice, setNotice] = useState<string | null>(null);
    const [errors, setErrors] = useState<Record<string, string>>({});
    const inputRefs = useRef(new Map<string, HTMLInputElement>());

    const pending = providers.filter((provider) => (drafts[provider.provider_id] ?? '').trim());

    function setDraft(providerId: string, value: string) {
        setDrafts((current) => ({ ...current, [providerId]: value }));
        setReviewing(false);
    }

    function focusNextEmpty(afterId: string, nextDrafts: Record<string, string>) {
        const order = providers.map((provider) => provider.provider_id);
        const start = order.indexOf(afterId);
        const next = order
            .slice(start + 1)
            .concat(order.slice(0, start + 1))
            .find((id) => !(nextDrafts[id] ?? '').trim());
        if (next) inputRefs.current.get(next)?.focus();
    }

    function handlePaste(providerId: string, event: React.ClipboardEvent<HTMLInputElement>) {
        const text = event.clipboardData.getData('text');
        const current = drafts[providerId] ?? '';
        // Importación de varias claves: solo sobre un campo vacío y solo
        // líneas NOMBRE=clave de las fuentes del catálogo; el resto se
        // rechaza sin conservar sus valores (nunca un .env completo).
        if (!current.trim() && looksLikeProviderKeyImport(text)) {
            event.preventDefault();
            const { accepted, rejectedNames, rejectedLines } = parseProviderKeyImport(text);
            const nextDrafts = { ...drafts, ...accepted };
            setDrafts(nextDrafts);
            setReviewing(false);
            const rejected = rejectedNames.length + rejectedLines;
            setNotice(
                rejected > 0
                    ? t('settings.dataProviders.importRejected', {
                          accepted: Object.keys(accepted).length,
                          rejected,
                          names: rejectedNames.join(', ') || '—',
                      })
                    : t('settings.dataProviders.importAccepted', {
                          accepted: Object.keys(accepted).length,
                      }),
            );
            focusNextEmpty(providerId, nextDrafts);
            return;
        }
        // Pegado de una sola clave que encaja: avanzar al siguiente campo
        // vacío para poder seguir pegando sin tocar el ratón.
        const value = text.trim();
        if (value && !/\s/.test(value) && keyFitsProvider(value)) {
            event.preventDefault();
            const nextDrafts = { ...drafts, [providerId]: value };
            setDrafts(nextDrafts);
            setReviewing(false);
            focusNextEmpty(providerId, nextDrafts);
        }
    }

    async function confirmSave() {
        setBusy(true);
        setNotice(null);
        const nextErrors: Record<string, string> = {};
        let saved = 0;
        // Cada clave viaja por separado: un fallo deja esa fuente
        // pendiente con su texto intacto y no deshace las demás.
        for (const provider of pending) {
            try {
                const view = await saveDataProviderKey(
                    provider.provider_id,
                    (drafts[provider.provider_id] ?? '').trim(),
                );
                saved += 1;
                setProviders((current) =>
                    current.map((entry) =>
                        entry.provider_id === view.provider_id ? view : entry,
                    ),
                );
                setDrafts((current) => ({ ...current, [provider.provider_id]: '' }));
            } catch {
                nextErrors[provider.provider_id] = t('settings.dataProviders.saveError');
            }
        }
        setErrors(nextErrors);
        setBusy(false);
        setReviewing(Object.keys(nextErrors).length > 0);
        if (saved > 0 && Object.keys(nextErrors).length === 0) {
            setNotice(t('settings.dataProviders.savedNotice', { count: saved }));
        } else if (saved > 0) {
            setNotice(t('settings.dataProviders.partialNotice', { count: saved }));
        }
    }

    async function remove(providerId: string) {
        setDeletingId(providerId);
        setNotice(null);
        try {
            const view = await deleteDataProviderKey(providerId);
            setProviders((current) =>
                current.map((entry) => (entry.provider_id === view.provider_id ? view : entry)),
            );
            setConfirmDeleteId(null);
            setNotice(t('settings.dataProviders.deletedNotice'));
        } catch {
            setErrors((current) => ({
                ...current,
                [providerId]: t('settings.dataProviders.deleteError'),
            }));
        } finally {
            setDeletingId(null);
        }
    }

    return (
        <div className="flex flex-col gap-4">
            {notice ? (
                <p role="status" className="rounded-lg border border-accent-border/40 bg-nav-active/10 p-3 text-base text-ink-heading">
                    {notice}
                </p>
            ) : null}

            <ul className="flex flex-col gap-3">
                {providers.map((provider) => {
                    const meta = dataProviderMeta(provider.provider_id);
                    const draft = drafts[provider.provider_id] ?? '';
                    const withoutKey = WITHOUT_KEY_KEYS[provider.provider_id];
                    return (
                        <li key={provider.provider_id} className="rounded-xl border border-theme-separator/70 p-4">
                            <div className="flex flex-wrap items-baseline justify-between gap-2">
                                <h3 className="text-base font-semibold text-ink-heading">{provider.name}</h3>
                                <span className="text-base text-ink-secondary">
                                    {provider.api_key_configured
                                        ? t('settings.dataProviders.savedUnverified', {
                                              last4: provider.api_key_last4 ?? '····',
                                          })
                                        : t('settings.dataProviders.notSaved')}
                                </span>
                            </div>
                            <p className="mt-1 text-base leading-snug text-ink-secondary">
                                {meta?.usage === 'active'
                                    ? t('settings.dataProviders.usageActive')
                                    : meta?.usage === 'manual'
                                      ? t('settings.dataProviders.usageManual')
                                      : t('settings.dataProviders.usageStoredOnly')}
                                {!provider.api_key_configured && withoutKey
                                    ? ` ${t(withoutKey)}`
                                    : ''}
                            </p>
                            <div className="mt-3 flex flex-wrap items-end gap-2">
                                <div className="min-w-56 flex-1">
                                    <label
                                        htmlFor={`data-provider-${provider.provider_id}`}
                                        className="text-base font-medium text-ink-heading"
                                    >
                                        {t('settings.dataProviders.keyLabel', { name: provider.name })}
                                    </label>
                                    <input
                                        id={`data-provider-${provider.provider_id}`}
                                        ref={(node) => {
                                            if (node) inputRefs.current.set(provider.provider_id, node);
                                            else inputRefs.current.delete(provider.provider_id);
                                        }}
                                        type="password"
                                        autoComplete="off"
                                        autoCapitalize="off"
                                        autoCorrect="off"
                                        spellCheck={false}
                                        value={draft}
                                        onChange={(event) => setDraft(provider.provider_id, event.target.value)}
                                        onPaste={(event) => handlePaste(provider.provider_id, event)}
                                        placeholder={
                                            provider.api_key_configured
                                                ? t('settings.dataProviders.keyPlaceholderReplace')
                                                : t('settings.dataProviders.keyPlaceholderNew')
                                        }
                                        aria-invalid={Boolean(errors[provider.provider_id])}
                                        className="mt-1 min-h-11 w-full rounded-lg border border-theme-separator appearance-light:border-input bg-surface-1 px-3 text-base text-ink-heading focus-visible:outline-2 focus-visible:outline-accent-ink"
                                    />
                                </div>
                                {meta ? (
                                    <a
                                        href={meta.signupUrl}
                                        target="_blank"
                                        rel="noreferrer"
                                        className="flex min-h-11 items-center rounded-lg border border-theme-separator px-3 text-base font-medium text-accent-ink hover:border-accent-border/50"
                                    >
                                        {t('settings.dataProviders.getKey')}
                                    </a>
                                ) : null}
                                {provider.api_key_configured ? (
                                    confirmDeleteId === provider.provider_id ? (
                                        <>
                                            <button
                                                type="button"
                                                disabled={deletingId === provider.provider_id}
                                                onClick={() => void remove(provider.provider_id)}
                                                className="min-h-11 rounded-lg border border-red-400/60 appearance-light:border-destructive/60 px-3 text-base font-medium text-feedback-error-detail disabled:opacity-50"
                                            >
                                                {t('settings.dataProviders.deleteConfirm')}
                                            </button>
                                            <button
                                                type="button"
                                                disabled={deletingId === provider.provider_id}
                                                onClick={() => setConfirmDeleteId(null)}
                                                className="min-h-11 rounded-lg border border-theme-separator px-3 text-base font-medium text-ink-heading disabled:opacity-50"
                                            >
                                                {t('settings.dataProviders.deleteCancel')}
                                            </button>
                                        </>
                                    ) : (
                                        <button
                                            type="button"
                                            onClick={() => setConfirmDeleteId(provider.provider_id)}
                                            className="min-h-11 rounded-lg border border-theme-separator px-3 text-base font-medium text-ink-heading hover:border-red-400/60 appearance-light:hover:border-destructive/60 hover:text-feedback-error-detail"
                                        >
                                            {t('settings.dataProviders.delete')}
                                        </button>
                                    )
                                ) : null}
                            </div>
                            {confirmDeleteId === provider.provider_id ? (
                                <p className="mt-2 text-base leading-relaxed text-ink-secondary">
                                    {t('settings.dataProviders.deleteNote')}
                                </p>
                            ) : null}
                            {errors[provider.provider_id] ? (
                                <p role="alert" className="mt-2 text-base text-feedback-error-detail">
                                    {errors[provider.provider_id]}
                                </p>
                            ) : null}
                        </li>
                    );
                })}
            </ul>

            {pending.length > 0 && !reviewing ? (
                <button
                    type="button"
                    onClick={() => setReviewing(true)}
                    className="min-h-11 self-start rounded-lg bg-chrome-avatar px-4 text-base font-semibold text-gray-950 appearance-light:text-primary-foreground"
                >
                    {t('settings.dataProviders.review', { count: pending.length })}
                </button>
            ) : null}

            {reviewing && pending.length > 0 ? (
                <section
                    aria-label={t('settings.dataProviders.reviewTitle')}
                    className="rounded-xl border border-accent-border/40 bg-nav-active/10 p-4"
                >
                    <h3 className="text-base font-semibold text-ink-heading">
                        {t('settings.dataProviders.reviewTitle')}
                    </h3>
                    <p className="mt-1 text-base leading-relaxed text-chrome-ink">
                        {t('settings.dataProviders.reviewBody')}
                    </p>
                    <ul className="mt-3 flex flex-col gap-2">
                        {pending.map((provider) => {
                            const draft = (drafts[provider.provider_id] ?? '').trim();
                            const licenseKey = licenseKeyFor(provider.license_note);
                            return (
                                <li key={provider.provider_id} className="text-base text-ink-heading">
                                    {provider.name} ·{' '}
                                    {provider.api_key_configured
                                        ? t('settings.dataProviders.reviewReplace')
                                        : t('settings.dataProviders.reviewNew')}{' '}
                                    <code className="text-base text-chrome-ink">····{draft.slice(-4)}</code>
                                    {provider.api_key_configured ? (
                                        <span className="block text-base leading-relaxed text-ink-secondary">
                                            {t('settings.dataProviders.replaceNote')}
                                        </span>
                                    ) : null}
                                    {provider.license_note ? (
                                        <span className="block text-base leading-relaxed text-ink-secondary">
                                            {licenseKey ? t(licenseKey) : provider.license_note}
                                        </span>
                                    ) : null}
                                </li>
                            );
                        })}
                    </ul>
                    <div className="mt-4 flex flex-wrap gap-2">
                        <button
                            type="button"
                            disabled={busy}
                            onClick={() => void confirmSave()}
                            className="min-h-11 rounded-lg bg-chrome-avatar px-4 text-base font-semibold text-gray-950 appearance-light:text-primary-foreground disabled:opacity-50"
                        >
                            {busy
                                ? t('settings.dataProviders.saving')
                                : t('settings.dataProviders.confirmSave')}
                        </button>
                        <button
                            type="button"
                            disabled={busy}
                            onClick={() => setReviewing(false)}
                            className="min-h-11 rounded-lg border border-theme-separator px-4 text-base font-medium text-ink-heading disabled:opacity-50"
                        >
                            {t('settings.dataProviders.back')}
                        </button>
                    </div>
                </section>
            ) : null}
        </div>
    );
}
