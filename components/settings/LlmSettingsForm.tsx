'use client';

import { useEffect, useMemo, useRef, useState, useSyncExternalStore } from 'react';
import { lazyToast as toast } from '@/lib/lazy-toast';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import {
    Select,
    SelectContent,
    SelectItem,
    SelectTrigger,
    SelectValue,
} from '@/components/ui/select';
import {
    saveLlmSettings,
    testLlmConnection,
    type LlmSettings,
    type LlmTestResult,
} from '@/lib/actions/llm-settings.actions';
import { useLocale, useT } from '@/lib/i18n/client';
import type { TranslationKey } from '@/lib/i18n/t';
import { createTranslator, type TranslateFn } from '@/lib/i18n/translate';
import { classifyError, getFriendlyErrorMessage } from '@/lib/types/errors';
import { LLM_PROVIDER_KEY_URLS, detectLlmProviderFromKey } from '@/lib/settings/llm-key-detect';
import { LLM_PROVIDER_CATEGORIES, filterLlmProviders } from '@/lib/settings/llm-provider-catalog';

/** Español por defecto (tests y llamadas sin hook). */
const esT: TranslateFn = createTranslator('es');

const REASONING_OPTIONS = [
    { value: '__unset__', label: 'settings.llm.reasoning.unset' },
    { value: 'none', label: 'settings.llm.reasoning.none' },
    { value: 'minimal', label: 'settings.llm.reasoning.minimal' },
    { value: 'low', label: 'settings.llm.reasoning.low' },
    { value: 'medium', label: 'settings.llm.reasoning.medium' },
    { value: 'high', label: 'settings.llm.reasoning.high' },
    { value: 'max', label: 'settings.llm.reasoning.max' },
] as const;

export function statusLabel(settings: LlmSettings, t: TranslateFn = esT): string {
    if (!settings.encryption_available) {
        return t('settings.llm.status.noEncryption');
    }
    if (settings.source === 'platform') {
        return t('settings.llm.status.platform');
    }
    if (settings.status === 'tenant') {
        return settings.api_key_last4
            ? t('settings.llm.status.tenantLast4', { last4: settings.api_key_last4 })
            : t('settings.llm.status.tenant');
    }
    if (settings.status === 'missing_key') {
        return t('settings.llm.status.missingKey');
    }
    return t('settings.llm.status.disabled');
}

/** Frase de estado en el idioma de la interfaz. El servidor la manda solo en
 *  castellano; se deriva de origen/estado y, si no se reconoce, se usa la suya. */
export function statusMessage(settings: LlmSettings, t: TranslateFn = esT): string {
    if (settings.source === 'platform') {
        if (settings.status === 'platform') return t('settings.llm.statusMessage.platformOn');
        if (settings.status === 'disabled') return t('settings.llm.statusMessage.platformOff');
    } else if (settings.source === 'tenant') {
        if (settings.status === 'tenant') return t('settings.llm.statusMessage.tenant');
        if (settings.status === 'missing_key') return t('settings.llm.statusMessage.missingKey');
        if (settings.status === 'disabled') return t('settings.llm.statusMessage.disabled');
    }
    return settings.message;
}

/** Resultado de «Probar conexión»: el servidor manda la frase solo en castellano
 *  (tenant_llm_settings_service.py). Se reconoce y se pinta en el idioma de la
 *  interfaz; si no se reconoce, se usa la suya. */
const TEST_FIXED: Record<string, TranslationKey> = {
    'El proveedor no respondio en 5 segundos.': 'settings.llm.testMessage.timeout',
    'No se pudo conectar con el proveedor.': 'settings.llm.testMessage.unreachable',
    'La URL del proveedor apunta a una direccion no publica.': 'settings.llm.testMessage.nonPublic',
    'El proveedor respondio, pero sin una lista de modelos legible: no se pudo verificar el modelo.': 'settings.llm.testMessage.noModelList',
    'Conexion correcta.': 'settings.llm.testMessage.ok',
};

export function testResultMessage(result: Pick<LlmTestResult, 'message' | 'model'>, t: TranslateFn = esT): string {
    const fixed = TEST_FIXED[result.message];
    if (fixed) return t(fixed);
    const http = /^El proveedor respondio HTTP (\d{3})\.$/.exec(result.message);
    if (http) return t('settings.llm.testMessage.http', { code: http[1] });
    const missing = /^El modelo '(.*)' no existe en este proveedor\. Revisa el nombre exacto en su lista de modelos\.$/.exec(result.message);
    if (missing) return t('settings.llm.testMessage.modelMissing', { model: missing[1] });
    return result.message;
}

/** Nombre del proveedor: el «otro compatible» viene del servidor en castellano. */
export function providerLabel(entry: { id: string; label: string }, t: TranslateFn = esT): string {
    return entry.id === 'custom' ? t('settings.llm.providerCustom') : entry.label;
}

const subscribeHydration = () => () => undefined;

export default function LlmSettingsForm({ initial, storedOnly = false }: { initial: LlmSettings; storedOnly?: boolean }) {
    const t = useT();
    const locale = useLocale();
    const providerIds = useMemo(
        () => new Set(initial.providers.map((provider) => provider.id)),
        [initial.providers],
    );
    const initialProvider = providerIds.has(initial.provider) ? initial.provider : 'opencode-go';
    const initialSpec = initial.providers.find((provider) => provider.id === initialProvider);
    const [status, setStatus] = useState(initial);
    const [provider, setProvider] = useState(initialProvider);
    const [baseUrl, setBaseUrl] = useState(
        initial.base_url ?? initialSpec?.base_url ?? '',
    );
    const [model, setModel] = useState(initial.model ?? initialSpec?.default_model ?? '');
    const [fallbackModel, setFallbackModel] = useState(initial.fallback_model ?? '');
    const [reasoningEffort, setReasoningEffort] = useState(
        initial.reasoning_effort ?? '__unset__',
    );
    const [apiKey, setApiKey] = useState('');
    const [clearApiKey, setClearApiKey] = useState(false);
    const [enabled, setEnabled] = useState(initial.enabled);
    const [busy, setBusy] = useState(false);
    // Sin JS aún no hay onSubmit: un submit nativo sería GET con las
    // credenciales en la URL. Botón deshabilitado hasta hidratar + method="post".
    const hydrated = useSyncExternalStore(subscribeHydration, () => true, () => false);
    const [testing, setTesting] = useState(false);
    const [testResult, setTestResult] = useState<LlmTestResult | null>(null);
    // Un fallo al guardar se queda en pantalla: un toast desaparece antes de poder leerlo y reintentar.
    const [saveError, setSaveError] = useState<{ message: string; stale: boolean } | null>(null);
    const [providerQuery, setProviderQuery] = useState('');
    const [providerCategory, setProviderCategory] = useState<string | null>(null);

    const spec = status.providers.find((entry) => entry.id === provider);
    const isCustom = spec?.requires_custom_url === true;
    const canStoreKey = status.encryption_available;
    const detection = detectLlmProviderFromKey(apiKey);
    const rejectedKey = detection?.kind === 'rejected';
    const detectedSpec = detection?.kind === 'provider'
        ? status.providers.find((entry) => entry.id === detection.provider)
        : undefined;
    const createKeyUrl = LLM_PROVIDER_KEY_URLS[provider];
    const probeTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
    useEffect(() => () => {
        if (probeTimer.current) clearTimeout(probeTimer.current);
    }, []);
    // The tenant test cannot use platform credentials. A saved key is bound
    // to its provider and URL; changing either requires a new key.
    const hasTestKey = Boolean(apiKey.trim()) || Boolean(
        status.source === 'tenant' && status.api_key_configured && !clearApiKey && provider === status.provider
        && (!isCustom || baseUrl.trim() === status.base_url),
    );
    // Guardar crea la fila del tenant, y con fila la plataforma ya no pone
    // su clave (fail-closed de facturación): guardar desde plataforma sin
    // clave —aunque se desmarque «usar esta configuración»— dejaba la IA
    // apagada en missing_key sin camino de vuelta en la interfaz. Lo mismo
    // con la IA propia activada y sin clave usable (borrada, o guardada
    // para otro proveedor/URL, que el servidor rechaza). Una fila ya
    // existente y desactivada sí se puede guardar sin clave: es el estado
    // honesto «IA propia desactivada».
    const saveBlockedNoKey = !hasTestKey && (status.source !== 'tenant' || enabled || (
        status.api_key_configured && !clearApiKey
    ));

    function changeProvider(next: string) {
        setProvider(next);
        const nextSpec = status.providers.find((entry) => entry.id === next);
        if (nextSpec && !nextSpec.requires_custom_url) {
            setBaseUrl(nextSpec.base_url);
            setModel(nextSpec.default_model);
        } else {
            setBaseUrl('');
            setModel('');
        }
        setTestResult(null);
    }

    /** Pegado único: el prefijo manda. Cambia proveedor (y el modelo solo si
     *  seguía siendo el por defecto anterior) sin tocar un modelo elegido. */
    function handleApiKey(value: string, pasted = false) {
        setApiKey(value);
        if (value) {
            // Sustituir la clave que se iba a borrar: la IA propia vuelve a
            // quedar activada, o guardar la clave nueva la dejaba apagada
            // en silencio por el desmarcado automático al borrar.
            if (clearApiKey) setEnabled(true);
            setClearApiKey(false);
        }
        const found = detectLlmProviderFromKey(value);
        if (found?.kind !== 'provider') return;
        const nextSpec = status.providers.find((entry) => entry.id === found.provider);
        if (!nextSpec) return;
        const nextModel = !model.trim() || model === spec?.default_model
            ? nextSpec.default_model
            : model;
        if (found.provider !== provider) {
            setProvider(found.provider);
            setBaseUrl(nextSpec.base_url);
            setModel(nextModel);
            setTestResult(null);
        }
        // Tras pegar una clave completa se prueba sola (debounce); teclear
        // a mano no, para no probar claves a medias.
        if (pasted && value.trim()) {
            if (probeTimer.current) clearTimeout(probeTimer.current);
            const probe = { provider: found.provider, model: nextModel, apiKey: value.trim() };
            probeTimer.current = setTimeout(() => void testConnection(probe), 700);
        }
    }

    async function submit(event: React.FormEvent<HTMLFormElement>) {
        event.preventDefault();
        if (rejectedKey || saveBlockedNoKey) return;
        setBusy(true);
        setSaveError(null);
        try {
            const saved = await saveLlmSettings({
                provider,
                model: model.trim(),
                base_url: isCustom ? baseUrl.trim() : null,
                fallback_model: fallbackModel.trim() || null,
                reasoning_effort: reasoningEffort === '__unset__' ? null : reasoningEffort,
                enabled,
                ...(apiKey.trim() ? { api_key: apiKey.trim() } : {}),
                ...(clearApiKey ? { clear_api_key: true } : {}),
            });
            setStatus(saved);
            setApiKey('');
            setClearApiKey(false);
            setTestResult(null);
            toast.success(t('settings.llm.saved'));
        } catch (cause) {
            setSaveError({ message: getFriendlyErrorMessage(cause, { locale }), stale: classifyError(cause) === 'stale' });
        } finally {
            setBusy(false);
        }
    }

    async function testConnection(override?: { provider: string; model: string; apiKey: string }) {
        if (!override && (!hasTestKey || rejectedKey)) return;
        const probeProvider = override?.provider ?? provider;
        const probeModel = (override?.model ?? model).trim();
        const probeKey = (override?.apiKey ?? apiKey).trim();
        setTesting(true);
        setTestResult(null);
        try {
            const result = await testLlmConnection({
                provider: probeProvider,
                model: probeModel,
                base_url: !override && isCustom ? baseUrl.trim() : null,
                ...(probeKey ? { api_key: probeKey } : {}),
            });
            const message = testResultMessage(result, t);
            setTestResult({ ...result, message });
            if (result.ok) {
                toast.success(message);
            } else {
                toast.error(message);
            }
        } catch {
            // Never reflect an upstream URL/key. Keep recovery in the form,
            // including production Server Action errors whose text is masked.
            const message = t('settings.llm.testFailed');
            setTestResult({ ok: false, status_code: null, provider: probeProvider, base_url: '', model: probeModel, message });
            toast.error(message);
        } finally {
            setTesting(false);
        }
    }

    return (
        <form aria-label={t('settings.llm.formAria')} className="space-y-4" method="post" onSubmit={submit}>
            <div className="rounded-lg border border-theme-separator/50 bg-surface-0/40 p-4 text-base">
                {storedOnly ? <p>{t('settings.llm.storedOnly')}</p> : (
                    <>
                        <div className="flex flex-wrap items-center gap-2">
                            <span className="font-medium text-ink-heading">{statusLabel(status, t)}</span>
                            <span className="rounded-full border border-chrome-search-border px-2 py-0.5 text-base text-ink-secondary">
                                {status.billing_scope === 'tenant' ? t('settings.llm.billingTenant') : t('settings.llm.billingPlatform')}
                            </span>
                        </div>
                        <p className="mt-1 text-ink-secondary">{statusMessage(status, t)}</p>
                    </>
                )}
                {status.source !== 'tenant' ? (
                    <p className="mt-2 rounded-lg border border-teal-800/50 appearance-light:border-accent-border bg-teal-950/30 appearance-light:bg-accent p-3 text-chrome-ink">
                        {t('settings.llm.byokPitch')}
                    </p>
                ) : null}
                {!status.encryption_available ? (
                    <p className="mt-2 text-ink-secondary">
                        {t('settings.llm.noEncryptionBody')}
                    </p>
                ) : null}
            </div>

            <div className="grid gap-4 md:grid-cols-2">
                <div className="space-y-2 md:col-span-2">
                    <label className="space-y-1 text-base text-chrome-ink" htmlFor="llm-provider-search">
                        <span>{t('settings.llm.providerSearchLabel')}</span>
                        <Input className="h-11" id="llm-provider-search" type="search" value={providerQuery} onChange={(event) => setProviderQuery(event.target.value)} placeholder={t('settings.llm.providerSearchPlaceholder')} />
                    </label>
                    <div className="flex flex-wrap gap-2" role="group" aria-label={t('settings.llm.providerSearchLabel')}>
                        <button type="button" onClick={() => setProviderCategory(null)} className="min-h-11 rounded-lg border border-theme-separator px-3 text-base">{t('settings.llm.providerCategoryAll')}</button>
                        {LLM_PROVIDER_CATEGORIES.map((cat) => (
                            <button key={cat} type="button" aria-pressed={providerCategory === cat} onClick={() => setProviderCategory(providerCategory === cat ? null : cat)} className="min-h-11 rounded-lg border border-theme-separator px-3 text-base">{t(`settings.llm.providerCategory.${cat}` as TranslationKey)}</button>
                        ))}
                    </div>
                </div>
                <label className="space-y-1 text-base text-chrome-ink" htmlFor="llm-provider">
                    <span>{t('settings.llm.provider')}</span>
                    <Select disabled={busy} onValueChange={changeProvider} value={provider}>
                        <SelectTrigger className="w-full data-[size=default]:h-11" id="llm-provider">
                            <SelectValue placeholder={t('settings.llm.providerPlaceholder')} />
                        </SelectTrigger>
                        <SelectContent>
                            {filterLlmProviders(status.providers, providerQuery, providerCategory, provider).map((entry) => (
                                <SelectItem key={entry.id} value={entry.id}>
                                    {providerLabel(entry, t)}
                                </SelectItem>
                            ))}
                        </SelectContent>
                    </Select>
                </label>

                <label className="space-y-1 text-base text-chrome-ink" htmlFor="llm-model">
                    <span>{t('settings.llm.model')}</span>
                    <Input
                        className="h-11"
                        autoComplete="off"
                        disabled={busy}
                        id="llm-model"
                        onChange={(event) => setModel(event.target.value)}
                        placeholder={t('settings.llm.modelPlaceholder')}
                        value={model}
                    />
                </label>

                {isCustom ? (
                    <label className="space-y-1 text-base text-chrome-ink md:col-span-2" htmlFor="llm-base-url">
                        <span>{t('settings.llm.baseUrl')}</span>
                        <Input
                            className="h-11"
                            autoComplete="off"
                            disabled={busy}
                            id="llm-base-url"
                            inputMode="url"
                            onChange={(event) => setBaseUrl(event.target.value)}
                            placeholder={t('settings.llm.baseUrlPlaceholder')}
                            value={baseUrl}
                        />
                        <span className="block text-base text-gray-500 appearance-light:text-ink-secondary">
                            {t('settings.llm.baseUrlHint')}
                        </span>
                    </label>
                ) : (
                    <p className="text-base text-ink-secondary md:col-span-2">
                        {t('settings.llm.providerUrl')} <span className="break-all text-chrome-ink">{spec?.base_url}</span>
                    </p>
                )}

                <label className="space-y-1 text-base text-chrome-ink" htmlFor="llm-fallback">
                    <span>{t('settings.llm.fallback')}</span>
                    <Input
                        className="h-11"
                        autoComplete="off"
                        disabled={busy}
                        id="llm-fallback"
                        onChange={(event) => setFallbackModel(event.target.value)}
                        placeholder={t('settings.llm.optional')}
                        value={fallbackModel}
                    />
                </label>

                <label className="space-y-1 text-base text-chrome-ink" htmlFor="llm-reasoning">
                    <span>{t('settings.llm.reasoningLabel')}</span>
                    <Select
                        disabled={busy}
                        onValueChange={setReasoningEffort}
                        value={reasoningEffort}
                    >
                        <SelectTrigger className="w-full data-[size=default]:h-11" id="llm-reasoning">
                            <SelectValue placeholder={t('settings.llm.reasoning.unset')} />
                        </SelectTrigger>
                        <SelectContent>
                            {REASONING_OPTIONS.map((option) => (
                                <SelectItem key={option.value} value={option.value}>
                                    {t(option.label)}
                                </SelectItem>
                            ))}
                        </SelectContent>
                    </Select>
                </label>

                <div className="space-y-1 text-base text-chrome-ink md:col-span-2">
                    <label htmlFor="llm-api-key">{t('settings.llm.apiKey')}</label>
                    <Input
                        className="h-11"
                        aria-describedby="llm-api-key-paste-help llm-api-key-help"
                        autoComplete="new-password"
                        disabled={busy || !canStoreKey}
                        id="llm-api-key"
                        onChange={(event) => handleApiKey(event.target.value)}
                        onPaste={(event) => {
                            const input = event.currentTarget;
                            const start = input.selectionStart ?? input.value.length;
                            const end = input.selectionEnd ?? input.value.length;
                            handleApiKey(
                                input.value.slice(0, start) + event.clipboardData.getData('text') + input.value.slice(end),
                                true,
                            );
                        }}
                        placeholder={
                            status.source === 'tenant' && status.api_key_configured && status.api_key_last4
                                ? t('settings.llm.apiKeySaved', { last4: status.api_key_last4 })
                                : t('settings.llm.apiKeyPaste')
                        }
                        type="password"
                        value={apiKey}
                    />
                    <p className="text-base text-chrome-ink" id="llm-api-key-paste-help">
                        {t('settings.llm.apiKeyPasteHelp')}
                    </p>
                    <span className="block text-base text-ink-secondary" id="llm-api-key-help">
                        {t('settings.llm.apiKeyHint')}
                    </span>
                </div>

                <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-base md:col-span-2">
                    {detection?.kind === 'provider' && detectedSpec ? (
                        <span role="status" className="text-accent-ink">
                            {t('settings.llm.detectedProvider', { provider: providerLabel(detectedSpec, t) })}
                        </span>
                    ) : detection?.kind === 'ambiguous' ? (
                        <span role="status" className="text-ink-secondary">{t('settings.llm.ambiguousKey')}</span>
                    ) : detection?.kind === 'rejected' ? (
                        <span role="alert" className="text-feedback-error-ink">
                            {t(detection.reason === 'anthropic-admin'
                                ? 'settings.llm.rejectedAnthropicAdmin'
                                : 'settings.llm.rejectedAnthropicOauth')}
                        </span>
                    ) : null}
                    {createKeyUrl && spec ? (
                        <a
                            className="inline-flex min-h-11 items-center text-accent-ink underline underline-offset-4 hover:text-chrome-level"
                            href={createKeyUrl}
                            rel="noopener noreferrer"
                            target="_blank"
                        >
                            {t('settings.llm.createKey', { provider: providerLabel(spec, t) })}
                        </a>
                    ) : null}
                </div>
                {canStoreKey && !storedOnly ? (
                    <div className="text-base md:col-span-2">
                        <p className="text-chrome-ink" id="llm-openrouter-help">
                            {t('settings.llm.connectOpenrouterHelp')}
                        </p>
                        {/* El inicio de OAuth debe ser una navegación completa y sin prefetch. */}
                        {/* eslint-disable-next-line @next/next/no-html-link-for-pages */}
                        <a
                            aria-describedby="llm-openrouter-help"
                            className="inline-flex min-h-11 items-center text-accent-ink underline underline-offset-4 hover:text-chrome-level"
                            href="/api/settings/llm/openrouter/start"
                        >
                            {t('settings.llm.connectOpenrouter')}
                        </a>
                    </div>
                ) : null}
            </div>

            {status.source === 'tenant' && status.api_key_configured ? (
                <label className="flex min-h-11 cursor-pointer items-start gap-3 py-2 text-base leading-6 text-chrome-ink">
                    <input
                        checked={clearApiKey}
                        disabled={busy}
                        onChange={(event) => {
                            setClearApiKey(event.target.checked);
                            if (event.target.checked) {
                                setApiKey('');
                                // La etiqueta promete «desactivar la IA
                                // propia»: sin desmarcar, guardar dejaba
                                // missing_key (IA apagada culpando a la
                                // clave) en vez del estado desactivado.
                                setEnabled(false);
                            }
                        }}
                        className="mt-0.5 size-5 shrink-0 accent-teal-500"
                        type="checkbox"
                    />
                    {t('settings.llm.clearKey')}
                </label>
            ) : null}

            <label className="flex min-h-11 cursor-pointer items-start gap-3 py-2 text-base leading-6 text-chrome-ink">
                <input
                    checked={enabled}
                    disabled={busy}
                    onChange={(event) => setEnabled(event.target.checked)}
                    className="mt-0.5 size-5 shrink-0 accent-teal-500"
                    type="checkbox"
                />
                {storedOnly ? t('settings.llm.useWhenAvailable') : t('settings.llm.useForAccount')}
            </label>

            <p className="text-base leading-snug text-ink-secondary">
                {t('settings.llm.paidNote')}{' '}
                {t('settings.llm.privacyPrefix')}{' '}
                <a className="inline-flex min-h-11 items-center text-accent-ink underline underline-offset-4 hover:text-chrome-level" href="/privacidad">{t('settings.llm.privacyLink')}</a>.
            </p>

            {testResult ? (
                <p
                    // Un fallo se anuncia como alerta; el éxito, como estado cortés.
                    {...(testResult.ok ? { role: 'status', 'aria-live': 'polite' as const } : { role: 'alert' })}
                    className={testResult.ok ? 'text-base text-accent-ink' : 'text-base text-ink-secondary'}
                >
                    {testResult.message}
                    {testResult.status_code ? ` (HTTP ${testResult.status_code})` : ''}
                </p>
            ) : null}

            <p className="text-base text-ink-secondary" id="llm-test-help">
                {t('settings.llm.testHelp')}
                {hasTestKey ? t('settings.llm.testHelpReady') : t('settings.llm.testHelpNoKey')}
            </p>
            {saveError ? (
                <div className="flex flex-wrap items-center gap-3">
                    <p role="alert" className="text-base text-feedback-error-ink">{saveError.message}</p>
                    {/* Cliente desfasado tras un despliegue: reintentar no sirve hasta recargar (el toast antiguo ya ofrecía este botón). */}
                    {saveError.stale ? (
                        <Button className="min-h-11" onClick={() => window.location.reload()} type="button" variant="outline">
                            {t('errors.friendly.reload')}
                        </Button>
                    ) : null}
                </div>
            ) : null}
            {saveBlockedNoKey ? (
                <p className="text-base text-ink-secondary" id="llm-save-needs-key">
                    {t('settings.llm.saveNeedsKey')}
                </p>
            ) : null}
            <div className="flex flex-wrap gap-2">
                <Button
                    aria-describedby={saveBlockedNoKey ? 'llm-save-needs-key' : undefined}
                    disabled={!hydrated || busy || rejectedKey || saveBlockedNoKey || !model.trim()}
                    type="submit"
                >
                    {busy ? t('settings.llm.saving') : t('settings.common.save')}
                </Button>
                <Button
                    aria-describedby="llm-test-help"
                    disabled={busy || testing || rejectedKey || !model.trim() || !hasTestKey}
                    onClick={() => void testConnection()}
                    type="button"
                    variant="outline"
                >
                    {testing ? t('settings.llm.testing') : t('settings.llm.test')}
                </Button>
            </div>
        </form>
    );
}
