'use client';

import { useEffect, useRef, useState } from 'react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { AlertTriangle, Camera, Check, Loader2, ShieldCheck, Upload, X } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { previewCaptureImage } from '@/lib/actions/portfolio-capture.actions';
import { confirmPortfolioImage, reviewPortfolioImage } from '@/lib/actions/portfolio-image.actions';
import { addToWatchlist } from '@/lib/actions/watchlist.actions';
import { getLlmSettings, type LlmSettings } from '@/lib/actions/llm-settings.actions';
import {
    captureBlockingFailures, captureCashDrafts, captureCheckWarnings, captureDrafts, captureGrossExposurePct,
    capturePending, fieldConfidence, type CaptureActionResult, type CaptureCashDraft, type CaptureDraft,
    type CapturePreview,
} from '@/lib/portfolio/capture-import';
import { imageFileError, normalizeImageQuantity, unwrapImageResult } from '@/lib/portfolio/image-import';
import { lazyToast as toast } from '@/lib/lazy-toast';
import { useT, useFormat } from '@/lib/i18n/client';

type Destination = 'portfolio' | 'watchlist' | 'both';
type PanelError = { kind: string; message: string };

/**
 * Importación por captura con LLM (clave BYOK del usuario), diseño cerrado
 * en fixwork/import-captura/diseno.md: proveedor/modelo declarados antes de
 * enviar, imagen no conservada (sin keep_image), vista previa editable con
 * confianza, texto leído y etiquetas INFERIDO/SIN_DATOS, cotejos del
 * backend pintados tal cual (la UI no recalcula: Σ cantidad×precio medio
 * es coste, no valor) y cotejo bloqueante que impide confirmar en cartera
 * sin acuse que lo salte. Commit: review+confirm existentes en cartera y
 * addToWatchlist en seguimiento.
 */
export default function ImportCapturePanel({ active, onImported }: { active: boolean; onImported: () => void }) {
    const ti = useT();
    const f = useFormat();
    const router = useRouter();
    // Totales leídos de la captura como texto («1234.5678», «1,234.56»):
    // se parsean y se pintan en el locale; lo abreviado («-5.30K») no
    // parsea y se normaliza sin inventar el importe exacto.
    const totalText = (value: string, currency: string | null): string => {
        const parsed = f.parseLocalizedNumber(value)
            ?? (Number.isFinite(Number(value)) ? Number(value) : null);
        if (parsed === null) {
            const alreadyLabelled = /[€$£]|\b[A-Z]{3}\b/.test(value);
            return f.normalizeVisibleFormat(currency && !alreadyLabelled ? `${value} ${currency}` : value);
        }
        if (currency && /^[A-Za-z]{3}$/.test(currency)) return f.formatMoney(parsed, currency.toUpperCase());
        return currency ? `${f.formatNumber(parsed)} ${currency}` : f.formatNumber(parsed);
    };
    const [busy, setBusy] = useState(false);
    const [error, setError] = useState<PanelError | null>(null);
    const [settings, setSettings] = useState<LlmSettings | null>(null);
    const [settingsFailed, setSettingsFailed] = useState(false);
    const [file, setFile] = useState<File | null>(null);
    const [preview, setPreview] = useState<CapturePreview | null>(null);
    const [drafts, setDrafts] = useState<CaptureDraft[]>([]);
    const [cashDrafts, setCashDrafts] = useState<CaptureCashDraft[]>([]);
    const [destination, setDestination] = useState<Destination>('portfolio');
    const [confirmAck, setConfirmAck] = useState(false);
    const [warningAck, setWarningAck] = useState(false);
    const [retryIn, setRetryIn] = useState(0);
    const galleryInput = useRef<HTMLInputElement>(null);
    const cameraInput = useRef<HTMLInputElement>(null);
    const previewHeading = useRef<HTMLHeadingElement>(null);
    const lock = useRef(false);
    const settingsRequested = useRef(false);

    // Declaración BYOK: proveedor/modelo concretos antes de enviar nada.
    useEffect(() => {
        if (!active || settingsRequested.current) return;
        settingsRequested.current = true;
        getLlmSettings().then(setSettings).catch(() => setSettingsFailed(true));
    }, [active]);

    const countingDown = retryIn > 0;
    useEffect(() => {
        if (!countingDown) return;
        const timer = setInterval(() => setRetryIn(seconds => Math.max(0, seconds - 1)), 1000);
        return () => clearInterval(timer);
    }, [countingDown]);

    const hasOwnKey = Boolean(settings?.api_key_configured && settings.source === 'tenant');
    const providerLabel = settings
        ? settings.providers.find(option => option.id === settings.provider)?.label ?? settings.provider
        : '';
    const canUpload = hasOwnKey && !busy && retryIn <= 0;

    async function run(action: () => Promise<void>) {
        if (lock.current) return;
        lock.current = true; setBusy(true);
        try { await action(); }
        catch (e) { setError({ kind: 'generic', message: e instanceof Error ? e.message : ti('portfolio.importImage.errorGeneric') }); }
        finally { lock.current = false; setBusy(false); }
    }

    function showResult(result: Extract<CaptureActionResult, { ok: false }>) {
        if (result.kind === 'no_byok') setError({ kind: result.kind, message: ti('portfolio.importCapture.errorNoByok') });
        else if (result.kind === 'unreadable') setError({ kind: result.kind, message: ti('portfolio.importCapture.errorUnreadable') });
        else if (result.kind === 'rate_limit') {
            const seconds = result.retryAfterSeconds && result.retryAfterSeconds > 0 ? Math.ceil(result.retryAfterSeconds) : 0;
            setRetryIn(seconds);
            setError({ kind: result.kind, message: seconds > 0
                ? ti('portfolio.importCapture.errorRateLimit', { seconds })
                : ti('portfolio.importCapture.errorRateLimitNoWait') });
        } else setError({ kind: result.kind, message: result.error });
    }

    async function readCapture(selected: File) {
        if (lock.current) return;
        // Una captura nueva invalida la revisión anterior incluso si falla al leerla.
        setFile(null); setPreview(null); setDrafts([]); setCashDrafts([]);
        setConfirmAck(false); setWarningAck(false);
        const invalid = imageFileError(selected, ti);
        if (invalid) { setError({ kind: 'generic', message: invalid }); return; }
        setFile(selected); setError(null);
        await run(async () => {
            const formData = new FormData();
            formData.set('image', selected);
            const result = await previewCaptureImage(formData);
            if (!result.ok) { showResult(result); return; }
            if (result.data.positions.length === 0) {
                setError({ kind: 'unreadable', message: ti('portfolio.importCapture.errorUnreadable') });
                return;
            }
            setPreview(result.data);
            setDrafts(captureDrafts(result.data));
            setCashDrafts(captureCashDrafts(result.data));
            requestAnimationFrame(() => previewHeading.current?.focus());
        });
    }

    function change(index: number, fields: Partial<CaptureDraft>) {
        setConfirmAck(false);
        setDrafts(old => old.map((row, i) => i === index ? { ...row, ...fields, edited: row.edited || !('include' in fields) } : row));
    }

    const blocking = preview ? captureBlockingFailures(preview.checks) : [];
    const checkWarnings = preview ? captureCheckWarnings(preview.checks) : [];
    const blockedForPortfolio = blocking.length > 0 && destination !== 'watchlist';
    const pending = preview ? capturePending(drafts, destination, ti) : null;
    const grossExposure = captureGrossExposurePct(drafts);
    const canConfirm = Boolean(preview) && !busy && pending === null && confirmAck
        && !blockedForPortfolio && (checkWarnings.length === 0 || warningAck);

    async function commit() {
        if (!preview || blockedForPortfolio) return;
        setError(null);
        await run(async () => {
            const included = drafts.filter(draft => draft.include);
            const done: string[] = [];
            const problems: string[] = [];
            if (destination !== 'watchlist') {
                if (!preview.imageHash) {
                    problems.push(ti('portfolio.importCapture.noImageHash'));
                } else {
                    try {
                        const rows = included.map(draft => ({
                            ticker: draft.ticker.trim().toUpperCase(),
                            quantity: normalizeImageQuantity(draft.quantity)!,
                            currency: draft.currency.trim().toUpperCase(),
                            confirmed: true,
                        }));
                        const review = unwrapImageResult(await reviewPortfolioImage(preview.imageHash, rows));
                        if (!review.can_confirm) throw new Error(ti('portfolio.importImage.noQuotes'));
                        const result = unwrapImageResult(await confirmPortfolioImage(review.review_id));
                        done.push(result.status === 'already_imported'
                            ? ti('portfolio.importCapture.alreadySaved')
                            : ti('portfolio.importCapture.donePortfolio', { n: result.positions_imported }));
                    } catch (e) {
                        problems.push(e instanceof Error ? e.message : ti('portfolio.importImage.errorGeneric'));
                    }
                }
            }
            if (destination !== 'portfolio') {
                let added = 0;
                for (const draft of included) {
                    const result = await addToWatchlist(draft.ticker.trim().toUpperCase());
                    if (result.success || result.code === 'duplicate') added++;
                    else problems.push(`${draft.ticker.trim().toUpperCase()}: ${result.message ?? ti('portfolio.importImage.errorGeneric')}`);
                }
                if (added > 0) done.push(ti('portfolio.importCapture.doneWatchlist', { n: added }));
            }
            if (problems.length > 0) {
                setError({ kind: 'partial', message: ti('portfolio.importCapture.donePartial', { detail: [...done, ...problems].join(' · ') }) });
                router.refresh();
                return;
            }
            toast.success(done.join(' · '));
            router.refresh();
            onImported();
        });
    }

    function confidenceNote(draft: CaptureDraft, field: string) {
        const value = fieldConfidence(draft.confidence, field);
        if (value === null) return null;
        const pct = f.formatPercent(value, { digits: 0 });
        return <span className={`text-xs ${value < 0.7 ? 'text-gray-300' : 'text-gray-400'}`}>
            {ti('portfolio.importCapture.confidence', { pct })}{value < 0.7 ? ` · ${ti('portfolio.importCapture.confidenceLow')}` : ''}
        </span>;
    }

    function field(index: number, draft: CaptureDraft, label: string, key: keyof CaptureDraft, confidenceField?: string) {
        const id = `capture-${index}-${key}`;
        return <label className="grid gap-1 text-sm text-gray-200" htmlFor={id}>{label}
            <Input id={id} aria-label={label} className="h-11 text-base" inputMode={key === 'ticker' || key === 'market' || key === 'currency' ? undefined : 'decimal'}
                value={String(draft[key] ?? '')} disabled={busy} maxLength={key === 'currency' ? 3 : undefined}
                autoCapitalize={key === 'ticker' || key === 'currency' ? 'characters' : undefined}
                aria-invalid={key === 'quantity' && draft.quantity.trim() !== '' && normalizeImageQuantity(draft.quantity) === null}
                onChange={e => change(index, { [key]: e.target.value } as Partial<CaptureDraft>)} />
            {confidenceField ? confidenceNote(draft, confidenceField) : null}
        </label>;
    }

    const destinations: Array<[Destination, string]> = [
        ['portfolio', ti('portfolio.importCapture.destPortfolio')],
        ['watchlist', ti('portfolio.importCapture.destWatchlist')],
        ['both', ti('portfolio.importCapture.destBoth')],
    ];

    return <div>
        <input ref={galleryInput} tabIndex={-1} aria-hidden="true" type="file" accept="image/png,image/jpeg,image/webp" disabled={!canUpload} className="sr-only"
            onChange={e => { const selected = e.target.files?.[0]; e.target.value = ''; if (selected) void readCapture(selected); }} />
        <input ref={cameraInput} tabIndex={-1} aria-hidden="true" type="file" accept="image/png,image/jpeg,image/webp" capture="environment" disabled={!canUpload} className="sr-only"
            onChange={e => { const selected = e.target.files?.[0]; e.target.value = ''; if (selected) void readCapture(selected); }} />
        {!preview && <>
            {!settings && !settingsFailed && <p role="status" className="text-sm text-gray-300">{ti('portfolio.importCapture.providerLoading')}</p>}
            {settingsFailed && <p role="alert" className="rounded-lg border border-gray-700 bg-gray-800/30 p-3 text-sm text-gray-200">{ti('portfolio.importCapture.providerUnknown')}</p>}
            {settings && !hasOwnKey && <div role="alert" className="rounded-lg border border-gray-700 bg-gray-800/30 p-3 text-sm text-gray-200">
                <p>{ti('portfolio.importCapture.errorNoByok')}</p>
                <Link href="/settings/ia" className="mt-1 inline-flex min-h-11 items-center font-semibold text-emerald-300 underline underline-offset-2 focus-visible:outline-2 focus-visible:outline-emerald-400">
                    {ti('portfolio.importCapture.errorNoByokCta')}</Link>
            </div>}
            {hasOwnKey && <p className="flex gap-2 rounded-lg border border-gray-700 bg-gray-800/40 p-3 text-sm leading-relaxed text-gray-100">
                <ShieldCheck className="h-4 w-4 shrink-0 text-emerald-300" aria-hidden="true" />
                {ti('portfolio.importCapture.providerDeclared', { provider: providerLabel, model: settings?.model ?? '' })}</p>}
            <div className="mt-3 grid gap-2 sm:grid-cols-2">
                <Button type="button" disabled={!canUpload} onClick={() => galleryInput.current?.click()}
                    className="min-h-14 whitespace-normal bg-emerald-400 text-gray-950 hover:bg-emerald-300">
                    <Upload className="mr-2 h-5 w-5" aria-hidden="true" />{ti('portfolio.importCapture.chooseCta')}
                </Button>
                <Button type="button" variant="outline" disabled={!canUpload} onClick={() => cameraInput.current?.click()}
                    className="min-h-14 whitespace-normal border-gray-600 text-gray-100">
                    <Camera className="mr-2 h-5 w-5" aria-hidden="true" />{ti('portfolio.importCapture.cameraCta')}
                </Button>
            </div>
            <p className="mt-3 text-sm text-gray-300">{ti('portfolio.importCapture.chooseHint')}</p>
            <p className="mt-1 text-xs text-gray-400">{ti('portfolio.importCapture.limits')}</p>
            <p className="mt-2 text-xs leading-relaxed text-gray-400">{ti('portfolio.importCapture.privacy')}</p>
        </>}
        {busy && <p role="status" className="mt-3 flex items-center gap-2 text-sm text-gray-200">
            <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />{ti('portfolio.importCapture.busy')}</p>}
        {error && <div role="alert" className="mt-3 rounded-lg border border-red-700 bg-red-950/40 p-3 text-sm text-red-100">
            <p>{error.message}</p>
            {error.kind === 'no_byok' && <Link href="/settings/ia"
                className="mt-2 inline-flex min-h-11 items-center font-semibold text-emerald-300 underline underline-offset-2 focus-visible:outline-2 focus-visible:outline-emerald-400">
                {ti('portfolio.importCapture.errorNoByokCta')}</Link>}
            {error.kind === 'rate_limit' && file && <Button type="button" variant="outline" disabled={busy || retryIn > 0}
                className="mt-2 min-h-11 border-gray-500 text-gray-100" onClick={() => void readCapture(file)}>
                {ti('portfolio.importCapture.retryCta')}{retryIn > 0 ? ` (${retryIn} s)` : ''}</Button>}
        </div>}
        {preview && <>
            <div className="flex items-start justify-between gap-3">
                <div>
                    <h3 ref={previewHeading} tabIndex={-1} className="font-semibold text-gray-50 focus:outline-none">{ti('portfolio.importCapture.previewTitle')}</h3>
                    <p className="mt-1 text-sm text-gray-300">{preview.broker
                        ? ti('portfolio.importCapture.brokerDetected', { broker: preview.broker })
                        : ti('portfolio.importCapture.brokerUnknown')}
                        {preview.brokerInferred ? ` · ${ti('portfolio.importCapture.tagInferred')}` : ''}
                        {preview.capturedAt ? ` · ${ti('portfolio.importCapture.capturedAt', { date: preview.capturedAt })}` : ''}</p>
                    {preview.brokerInferred && <p className="mt-1 text-xs text-gray-300">{ti('portfolio.importCapture.brokerInferred')}</p>}
                    <p className="mt-1 text-xs text-gray-400">{preview.baseCurrency
                        ? ti('portfolio.importCapture.baseCurrency', { currency: preview.baseCurrency })
                        : ti('portfolio.importCapture.baseCurrencyUnknown')}</p>
                </div>
                <Button type="button" variant="ghost" size="sm" disabled={busy} className="min-h-11 text-gray-200"
                    onClick={() => galleryInput.current?.click()}>{ti('portfolio.importImage.changeImage')}</Button>
            </div>
            {preview.warnings.length > 0 && <div className="mt-3 rounded-lg border border-gray-700 bg-gray-800/30 p-3 text-sm text-gray-200">
                <p className="font-semibold">{ti('portfolio.importCapture.warningsTitle')}</p>
                <ul className="mt-1 list-disc pl-5">{preview.warnings.map(warning => <li key={warning}>{warning}</li>)}</ul>
            </div>}
            <div className="mt-4 grid gap-3">
                {drafts.map((draft, index) => <section key={index} aria-label={ti('portfolio.importImage.rowAria', { n: index + 1 })}
                    className={`grid gap-3 rounded-xl border border-gray-700 bg-gray-800/30 p-4 ${draft.include ? '' : 'opacity-60'}`}>
                    <div className="flex flex-wrap items-center justify-between gap-2">
                        <span className="text-xs font-medium uppercase tracking-wide text-gray-300">{ti('portfolio.importImage.positionLabel', { n: index + 1 })}</span>
                        {draft.edited && <span className="rounded bg-sky-400/15 px-2 py-0.5 text-xs text-sky-200">{ti('portfolio.importCapture.editedByUser')}</span>}
                        {fieldConfidence(draft.confidence, 'ticker') === null && typeof draft.confidence !== 'number'
                            ? <span className="text-xs text-gray-400">{ti('portfolio.importCapture.confidenceUnknown')}</span>
                            : confidenceNote(draft, 'ticker')}
                    </div>
                    {draft.rawText && <p className="break-words text-xs text-gray-400">{ti('portfolio.importCapture.rawRead', { raw: draft.rawText })}</p>}
                    <div className="grid grid-cols-2 gap-3">
                        {field(index, draft, ti('portfolio.importCapture.tickerLabel'), 'ticker')}
                        {field(index, draft, ti('portfolio.importCapture.marketLabel'), 'market')}
                        {field(index, draft, ti('portfolio.importImage.quantityLabel'), 'quantity', 'quantity')}
                        {field(index, draft, ti('portfolio.importCapture.currencyLabel'), 'currency')}
                        {field(index, draft, ti('portfolio.importCapture.priceLabel'), 'price', 'price')}
                        {field(index, draft, ti('portfolio.importCapture.avgPriceLabel'), 'avgPrice', 'avg_price')}
                        {field(index, draft, ti('portfolio.importCapture.marketValueLabel'), 'marketValue', 'market_value')}
                        {field(index, draft, ti('portfolio.importCapture.weightLabel'), 'weightPctNetliq', 'weight_pct_netliq')}
                        {field(index, draft, ti('portfolio.importCapture.pnlLabel'), 'pnlPct', 'pnl_pct')}
                    </div>
                    {!draft.currency && <p className="text-xs text-gray-300">{ti('portfolio.importCapture.currencyNoData')}</p>}
                    <div className="flex flex-wrap items-center justify-between gap-2">
                        <label className="flex min-h-11 items-center gap-3 text-sm text-gray-200">
                            <input className="h-5 w-5 accent-emerald-400" type="checkbox" checked={draft.include} disabled={busy}
                                onChange={e => change(index, { include: e.target.checked })} />{ti('portfolio.importCapture.includeLabel')}</label>
                        <Button type="button" variant="ghost" disabled={busy} className="min-h-11 text-gray-200"
                            onClick={() => { setConfirmAck(false); setDrafts(old => old.filter((_, i) => i !== index)); }}>
                            <X className="mr-1 h-4 w-4" aria-hidden="true" />{ti('portfolio.importCapture.removeRow')}</Button>
                    </div>
                </section>)}
            </div>
            <Button type="button" variant="outline" disabled={busy || drafts.length >= 60} className="mt-3 min-h-11 w-full border-gray-600 text-gray-100"
                onClick={() => setDrafts(old => [...old, { ticker: '', market: '', currency: '', quantity: '', price: '', avgPrice: '', marketValue: '', weightPctNetliq: '', pnlPct: '', rawText: null, confidence: null, include: true, edited: true }])}>
                {ti('portfolio.importCapture.addRow')}</Button>
            {grossExposure !== null && grossExposure > 100 && <p className="mt-3 rounded-lg border border-sky-800 bg-sky-950/30 p-3 text-sm text-sky-100">
                {ti('portfolio.importCapture.leverage', { pct: f.formatPercent(grossExposure, { fromRatio: false, digits: 1 }) })}</p>}
            {cashDrafts.length > 0 && <section aria-label={ti('portfolio.importCapture.cashTitle')} className="mt-4 rounded-xl border border-gray-700 bg-gray-800/30 p-4">
                <h4 className="text-sm font-semibold text-gray-100">{ti('portfolio.importCapture.cashTitle')}</h4>
                <div className="mt-2 grid gap-3">
                    {cashDrafts.map((cash, index) => <div key={index} className="grid gap-2">
                        <div className="grid grid-cols-2 gap-3">
                            <label className="grid gap-1 text-sm text-gray-200" htmlFor={`capture-cash-${index}-currency`}>{ti('portfolio.importCapture.currencyLabel')}
                                <Input id={`capture-cash-${index}-currency`} aria-label={ti('portfolio.importCapture.currencyLabel')} className="h-11 text-base" value={cash.currency} disabled={busy} maxLength={3}
                                    onChange={e => setCashDrafts(old => old.map((row, i) => i === index ? { ...row, currency: e.target.value, edited: true } : row))} /></label>
                            <label className="grid gap-1 text-sm text-gray-200" htmlFor={`capture-cash-${index}-amount`}>{ti('portfolio.importCapture.cashAmountLabel')}
                                <Input id={`capture-cash-${index}-amount`} aria-label={ti('portfolio.importCapture.cashAmountLabel')} className="h-11 text-base" inputMode="decimal" value={cash.amount} disabled={busy}
                                    onChange={e => setCashDrafts(old => old.map((row, i) => i === index ? { ...row, amount: e.target.value, edited: true } : row))} /></label>
                        </div>
                        <p className={`text-xs ${cash.exact ? 'text-gray-400' : 'text-gray-300'}`}>
                            {cash.rawText ? `${ti('portfolio.importCapture.rawRead', { raw: cash.rawText })} · ` : ''}
                            {cash.exact ? ti('portfolio.importCapture.cashExact') : ti('portfolio.importCapture.cashAbbreviated')}
                            {cash.edited ? ` · ${ti('portfolio.importCapture.editedByUser')}` : ''}</p>
                    </div>)}
                </div>
                <p className="mt-2 text-xs text-gray-400">{ti('portfolio.importCapture.cashNote')}</p>
            </section>}
            {preview.totals && <section aria-label={ti('portfolio.importCapture.totalsTitle')} className="mt-4 rounded-xl border border-gray-700 bg-gray-800/30 p-4 text-sm text-gray-200">
                <h4 className="font-semibold text-gray-100">{ti('portfolio.importCapture.totalsTitle')}</h4>
                <dl className="mt-2 grid gap-1">
                    {preview.totals.positionsValue !== null && <div className="flex justify-between gap-3"><dt>{ti('portfolio.importCapture.totalsPositions')}</dt>
                        <dd className="tabular-nums">{totalText(preview.totals.positionsValue, preview.totals.currency)}</dd></div>}
                    {preview.totals.cashTotal !== null && <div className="flex justify-between gap-3"><dt>{ti('portfolio.importCapture.totalsCash')}</dt>
                        <dd className="tabular-nums">{totalText(preview.totals.cashTotal, preview.totals.currency)}
                            {preview.totals.cashTotalExact ? '' : ` · ${ti('portfolio.importCapture.cashAbbreviated')}`}</dd></div>}
                    {preview.totals.totalValue !== null && <div className="flex justify-between gap-3 font-semibold"><dt>{ti('portfolio.importCapture.totalsTotal')}</dt>
                        <dd className="tabular-nums">{totalText(preview.totals.totalValue, preview.totals.currency)}</dd></div>}
                </dl>
            </section>}
            {preview.checks.length > 0 && <section aria-label={ti('portfolio.importCapture.checksTitle')} className="mt-4">
                <h4 className="text-sm font-semibold text-gray-100">{ti('portfolio.importCapture.checksTitle')}</h4>
                <ul className="mt-2 grid gap-2">
                    {preview.checks.map(check => {
                        const isBlocking = blocking.includes(check);
                        const isWarning = checkWarnings.includes(check);
                        const label = isBlocking ? ti('portfolio.importCapture.checkFailed')
                            : check.verdict === 'pass_with_residual' ? ti('portfolio.importCapture.checkResidual')
                            : check.verdict === 'insufficient_data' ? ti('portfolio.importCapture.checkInsufficient')
                            : isWarning ? ti('portfolio.importCapture.checkWarning')
                            : ti('portfolio.importCapture.checkOk');
                        return <li key={check.id} className={`flex gap-2 rounded-lg border p-3 text-sm ${isBlocking
                            ? 'border-red-700 bg-red-950/40 text-red-100'
                            : isWarning ? 'border-gray-700 bg-gray-800/30 text-gray-200'
                            : 'border-gray-700 bg-gray-800/30 text-gray-200'}`}>
                            {isBlocking || isWarning
                                ? <AlertTriangle className="h-4 w-4 shrink-0" aria-hidden="true" />
                                : <Check className="h-4 w-4 shrink-0 text-emerald-300" aria-hidden="true" />}
                            <span><strong>{label}.</strong> {check.detail}</span>
                        </li>;
                    })}
                </ul>
            </section>}
            <div className="mt-4 rounded-lg border border-gray-700 bg-gray-800/40 p-3 text-xs leading-relaxed text-gray-300">
                <p className="font-semibold text-gray-100">{ti('portfolio.importCapture.absentTitle')} · {ti('portfolio.importCapture.tagNoData')}</p>
                <p className="mt-1">{ti('portfolio.importCapture.absentBody')}</p>
            </div>
            <fieldset className="mt-4">
                <legend className="text-sm font-semibold text-gray-100">{ti('portfolio.importCapture.destinationLegend')}</legend>
                <div className="mt-2 grid gap-2 sm:grid-cols-3">
                    {destinations.map(([value, label]) =>
                        <label key={value} className={`flex min-h-11 cursor-pointer items-center gap-2 rounded-lg border p-3 text-sm ${destination === value
                            ? 'border-emerald-400 bg-emerald-400/10 text-gray-50' : 'border-gray-700 text-gray-200'}`}>
                            <input type="radio" name="capture-destination" className="h-5 w-5 accent-emerald-400" value={value}
                                checked={destination === value} disabled={busy}
                                onChange={() => { setDestination(value); setConfirmAck(false); }} />
                            {label}</label>)}
                </div>
                <p className="mt-2 text-xs text-gray-400">{ti('portfolio.importCapture.destinationNote')}</p>
            </fieldset>
            {blockedForPortfolio && <p role="alert" className="mt-4 rounded-lg border border-red-700 bg-red-950/40 p-3 text-sm text-red-100">
                {ti('portfolio.importCapture.blockedNote')}</p>}
            {checkWarnings.length > 0 && <label className="mt-4 flex min-h-11 items-start gap-3 text-sm text-gray-200">
                <input className="mt-0.5 h-5 w-5 shrink-0 accent-gray-500" type="checkbox" checked={warningAck} disabled={busy}
                    onChange={e => setWarningAck(e.target.checked)} />{ti('portfolio.importCapture.warningAck')}</label>}
            <label className="mt-3 flex min-h-11 items-start gap-3 text-sm text-gray-100">
                <input className="mt-0.5 h-5 w-5 shrink-0 accent-emerald-400" type="checkbox" checked={confirmAck} disabled={busy}
                    onChange={e => setConfirmAck(e.target.checked)} />{ti('portfolio.importCapture.confirmAck')}</label>
            {pending && !busy && <p role="status" className="mt-2 text-xs text-gray-300">{pending}</p>}
            <Button type="button" disabled={!canConfirm} onClick={() => void commit()}
                className="mt-3 min-h-12 w-full whitespace-normal bg-emerald-400 text-gray-950 hover:bg-emerald-300">
                {ti('portfolio.importCapture.confirmCta')}</Button>
        </>}
    </div>;
}
