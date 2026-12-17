'use client';

import { useEffect, useId, useRef, useState, useSyncExternalStore } from 'react';
import Link from 'next/link';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import { BellPlus, Loader2 } from 'lucide-react';
import { createAlertResult, getAlertTickerQuote, type AlertTickerQuote, type AlertType } from '@/lib/actions/alerts.actions';
import { lazyToast as toast } from '@/lib/lazy-toast';
import { showErrorToast } from '@/lib/toast';
import { classifyError, getFriendlyErrorMessage } from '@/lib/types/errors';
import { isValidCurrencyCode } from '@/lib/format';
import { useFormat, useLocale, useT } from '@/lib/i18n/client';

const subscribeHydration = () => () => undefined;

// Etiquetas y textos de ejemplo en alerts.types.* / alerts.quick.* (es y en).
const ALERT_TYPES = [
  { value: 'price_above', labelKey: 'alerts.types.priceAbove', needsValue: true, placeholderKey: 'alerts.quick.targetPrice' },
  { value: 'price_below', labelKey: 'alerts.types.priceBelow', needsValue: true, placeholderKey: 'alerts.quick.targetPrice' },
  // El atajo solo cubre subidas (operador '>' fijo, valor positivo): la
  // etiqueta, el campo y la confirmación lo dicen explícitamente y la nota
  // remite a Alertas para las bajadas. El tipo compartido
  // alerts.types.priceChange queda para Alertas, donde la dirección se elige.
  { value: 'price_change', labelKey: 'alerts.quick.typePriceChange', needsValue: true, placeholderKey: 'alerts.quick.targetChange' },
  { value: 'news', labelKey: 'alerts.types.news', needsValue: false, placeholderKey: null },
  { value: 'earnings', labelKey: 'alerts.types.earnings', needsValue: false, placeholderKey: null },
] as const satisfies ReadonlyArray<{ value: AlertType; labelKey: string; needsValue: boolean; placeholderKey: string | null }>;

/**
 * Cuerpo del popover de «Alerta de precio»: selector de tipo, objetivo y
 * envío. Carga diferido al abrir el popover (ver QuickAlertButton).
 */
export default function QuickAlertPopoverBody({ ticker, currency }: { ticker: string; currency?: string | null }) {
  const t = useT();
  const { formatMoney, formatNumber, parseLocalizedNumber } = useFormat();
  const locale = useLocale();
  const hydrated = useSyncExternalStore(subscribeHydration, () => true, () => false);
  const inputId = useId();
  const errorId = useId();
  const thresholdNoteId = useId();
  const changeNoteId = useId();
  const [type, setType] = useState<AlertType>('price_above');
  const [price, setPrice] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [confirmation, setConfirmation] = useState<string | null>(null);
  // Precio actual del valor: sin él, fijar un umbral de precio es crear
  // a ciegas (no se sabe si ya se cumple ni a qué distancia queda).
  const [quoteState, setQuoteState] = useState<{
    loading: boolean;
    quote: AlertTickerQuote | null;
    checked: boolean;
  }>({ loading: false, quote: null, checked: false });
  const [quoteRetry, setQuoteRetry] = useState(0);

  useEffect(() => {
    const fetchQuote = typeof getAlertTickerQuote === 'function' ? getAlertTickerQuote : null;
    if (!fetchQuote) {
      setQuoteState({ loading: false, quote: null, checked: true });
      return;
    }
    let cancelled = false;
    setQuoteState((prev) => ({ ...prev, loading: true }));
    Promise.resolve(fetchQuote(ticker))
      .then((result) => {
        if (!cancelled) setQuoteState({ loading: false, quote: result ?? null, checked: true });
      })
      .catch(() => {
        if (!cancelled) setQuoteState({ loading: false, quote: null, checked: true });
      });
    return () => { cancelled = true; };
  }, [ticker, quoteRetry]);
  const alertRef = useRef<HTMLParagraphElement>(null);
  // Reintentar desde el toast debe crear con los valores actuales, no los del
  // render que falló (el usuario pudo editarlos entre el fallo y Reintentar).
  const createRef = useRef<() => Promise<void>>(async () => {});

  // Foco al error: al importe cuando existe, si no a la propia alerta.
  useEffect(() => {
    if (!error) return;
    const field = document.getElementById(inputId);
    (field ?? alertRef.current)?.focus();
  }, [error, inputId]);

  const meta = ALERT_TYPES.find((item) => item.value === type) ?? ALERT_TYPES[0];
  const metaLabel = t(meta.labelKey);
  const isPriceThreshold = type === 'price_above' || type === 'price_below';
  const description = [isPriceThreshold ? thresholdNoteId : null, type === 'price_change' ? changeNoteId : null, error ? errorId : null].filter(Boolean).join(' ');
  const metaPlaceholder = meta.placeholderKey ? t(meta.placeholderKey) : '';
  const thresholdUnit = isValidCurrencyCode(currency) ? currency.trim() : null;
  const numericValue = parseLocalizedNumber(price);

  const onCreate = async () => {
    // El Reintentar del toast puede llegar con una creación en curso.
    if (busy) return;
    setConfirmation(null);
    let value: number | string = '';
    if (meta.needsValue) {
      if (numericValue === null || !Number.isFinite(numericValue) || numericValue <= 0) {
        setError(
          type === 'price_change'
            ? t('alerts.quick.invalidChange')
            : t('alerts.quick.invalidPrice'),
        );
        return;
      }
      value = numericValue;
    }
    // Antes de cualquier await (cotización incluida): dos clics no
    // pueden colarse mientras se evalúa el precio.
    setBusy(true);
    if (meta.needsValue && !quoteState.quote) {
      // Clic antes de que la cotización resuelva: se evalúa el precio
      // ahora y solo se crea si hay uno. Si ya se comprobó que no hay
      // precio, el botón está deshabilitado y el reintento es visible.
      if (quoteState.checked) {
        setError(t('alerts.form.priceQuoteRequired'));
        setBusy(false);
        return;
      }
      const fetchQuote = typeof getAlertTickerQuote === 'function' ? getAlertTickerQuote : null;
      const quote = fetchQuote ? await fetchQuote(ticker).catch(() => null) : null;
      setQuoteState({ loading: false, quote: quote ?? null, checked: true });
      if (!quote) {
        setError(t('alerts.form.priceQuoteRequired'));
        setBusy(false);
        return;
      }
    }
    setError(null);
    try {
      const result = await createAlertResult({
        symbol: ticker,
        type,
        condition: {
          operator: type === 'price_below' ? '<' : '>',
          value,
        },
      });
      if (!result.ok) {
        // Rechazo de negocio (símbolo no reconocido, duplicada): su mensaje,
        // nunca «motor caído, reintenta» (ver createAlertResult). Aviso
        // persistente junto al campo; el duplicado además informa por toast.
        setError(result.message);
        if (result.cause === 'duplicate') toast.info(result.message);
        return;
      }
      const message = !meta.needsValue
        ? t('alerts.quick.createdSimple', { ticker, label: metaLabel })
        : type === 'price_change'
          ? t('alerts.quick.createdChange', { ticker, value: `${formatNumber(Number(value), { maximumFractionDigits: 20 })}${locale === 'en' ? '%' : ' %'}` })
          : t('alerts.quick.createdValue', { ticker, label: metaLabel.toLowerCase(), value: thresholdUnit ? formatMoney(Number(value), thresholdUnit, { maximumFractionDigits: 20 }) : formatNumber(Number(value), { maximumFractionDigits: 20 }) });
      setConfirmation(message);
      toast.success(message);
      setPrice('');
    } catch (cause) {
      // Aviso siempre visible junto al campo; el toast solo cuando aporta una acción (Reintentar/Recargar) o es informativo.
      setError(getFriendlyErrorMessage(cause, { locale }));
      const kind = classifyError(cause);
      if (kind === 'offline' || kind === 'rate_limited' || kind === 'stale' || kind === 'duplicate') {
        showErrorToast(cause, {
          duplicateMessage: t('alerts.quick.duplicate'),
          onRetry: () => void createRef.current(),
        });
      }
    } finally {
      setBusy(false);
    }
  };
  useEffect(() => {
    createRef.current = onCreate;
  });

  // "Ver alertas" abre /alerts (href exacto que espera el e2e) para tipos
  // avanzados o edición.
  const deepLink = '/alerts';

  return (
    <div className="flex flex-col gap-3">
      <Select value={type} onValueChange={(value: AlertType) => { setType(value); setError(null); setConfirmation(null); }}>
        <SelectTrigger
          aria-label={t('alerts.quick.typeLabel')}
          className="h-11 w-full bg-surface-1 text-base sm:h-9 sm:text-sm"
        >
          <SelectValue />
        </SelectTrigger>
        <SelectContent className="bg-gray-900 border-gray-600">
          {ALERT_TYPES.map((item) => (
            <SelectItem key={item.value} value={item.value}>{t(item.labelKey)}</SelectItem>
          ))}
        </SelectContent>
      </Select>
      {meta.needsValue ? (
        quoteState.loading && !quoteState.quote ? (
          <p className="text-sm text-gray-300">{t('alerts.form.currentPriceLoading')}</p>
        ) : quoteState.quote ? (
          <p className="text-base text-gray-200 tabular-nums">
            {t('alerts.form.currentPriceLabel', {
              price: formatNumber(quoteState.quote.price, { maximumFractionDigits: 4 })
                + (quoteState.quote.currency ? ` ${quoteState.quote.currency}` : ''),
            })}
          </p>
        ) : quoteState.checked ? (
          <p className="flex flex-wrap items-center gap-2 text-sm text-gray-400">
            {t('alerts.form.currentPriceUnavailable')}
            <Button type="button" variant="outline" size="sm"
              onClick={() => setQuoteRetry((retry) => retry + 1)}
              className="min-h-[44px] px-3 text-sm">
              {t('alerts.form.retryQuote')}
            </Button>
          </p>
        ) : null
      ) : null}
      {meta.needsValue ? (
        <Input
          id={inputId}
          value={price}
          onChange={(e) => { setPrice(e.target.value); setError(null); setConfirmation(null); }}
          // type="text" (no "number"): Chrome rechaza la coma decimal en
          // inputs numéricos y parseLocalizedNumber ya tolera "8,5" es-ES.
          type="text"
          inputMode="decimal"
          placeholder={isPriceThreshold && thresholdUnit ? `${metaPlaceholder} (${thresholdUnit})` : metaPlaceholder}
          aria-label={type === 'price_change' ? t('alerts.quick.changeAria') : thresholdUnit ? t('alerts.quick.priceAria', { currency: thresholdUnit }) : t('alerts.quick.targetPrice')}
          aria-invalid={Boolean(error)}
          aria-describedby={description || undefined}
          className="h-11 w-full bg-surface-1 text-base sm:h-9 sm:text-sm"
        />
      ) : null}
      {isPriceThreshold ? <p id={thresholdNoteId} className="text-xs text-gray-400">{t('alerts.form.thresholdNote')}</p> : null}
      {type === 'price_change' ? <p id={changeNoteId} className="text-xs text-gray-400">{t('alerts.quick.changeNote')}</p> : null}
      {error ? (
        <p id={errorId} role="alert" tabIndex={-1} ref={alertRef} className="text-xs text-gray-400">{error}</p>
      ) : null}
      <div role="status" aria-atomic="true" className={confirmation ? 'text-xs text-teal-300' : 'sr-only'}>
        {confirmation}
      </div>
      <div className="flex items-center gap-2">
        <Button size="sm" variant="outline" onClick={onCreate}
          disabled={busy || !hydrated || (meta.needsValue && quoteState.checked && !quoteState.quote)}
          title={meta.needsValue && quoteState.checked && !quoteState.quote ? t('alerts.form.priceQuoteRequired') : undefined}
          aria-busy={busy} className="min-h-[44px] flex-1 gap-1.5 px-3 text-sm sm:min-h-0 sm:h-9">
          {busy ? <Loader2 aria-hidden="true" className="h-4 w-4 animate-spin" /> : <BellPlus aria-hidden="true" className="h-4 w-4" />}
          {t('alerts.quick.create')}
        </Button>
        <Button size="sm" variant="ghost" asChild className="min-h-[44px] px-3 text-sm text-gray-300 sm:min-h-0 sm:h-9">
          <Link href={deepLink}>{t('alerts.quick.viewAlerts')}</Link>
        </Button>
      </div>
    </div>
  );
}
