'use client';

import { useEffect, useRef, useState, useSyncExternalStore } from 'react';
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
import { createAlertResult, type AlertType } from '@/lib/actions/alerts.actions';
import { lazyToast as toast } from '@/lib/lazy-toast';
import { showErrorToast } from '@/lib/toast';
import { classifyError, getFriendlyErrorMessage } from '@/lib/types/errors';
import { useFormat, useLocale, useT } from '@/lib/i18n/client';

const subscribeHydration = () => () => undefined;

// Etiquetas y textos de ejemplo en alerts.types.* / alerts.quick.* (es y en).
const ALERT_TYPES = [
  { value: 'price_above', labelKey: 'alerts.types.priceAbove', needsValue: true, placeholderKey: 'alerts.quick.targetPrice' },
  { value: 'price_below', labelKey: 'alerts.types.priceBelow', needsValue: true, placeholderKey: 'alerts.quick.targetPrice' },
  { value: 'price_change', labelKey: 'alerts.types.priceChange', needsValue: true, placeholderKey: 'alerts.quick.targetChange' },
  { value: 'news', labelKey: 'alerts.types.news', needsValue: false, placeholderKey: null },
  { value: 'earnings', labelKey: 'alerts.types.earnings', needsValue: false, placeholderKey: null },
] as const satisfies ReadonlyArray<{ value: AlertType; labelKey: string; needsValue: boolean; placeholderKey: string | null }>;

// Símbolo visible junto al precio objetivo: la alerta es sobre el precio
// del mercado del valor, así que la divisa es la de su bolsa, no siempre $.
const CURRENCY_SYMBOL: Record<string, string> = {
  EUR: '€',
  // '$' para USD: es lo habitual en es-ES y coincide con los tests E2E existentes.
  USD: '$',
  GBP: '£',
  GBX: 'p',
  JPY: '¥',
  CHF: 'CHF ',
  SEK: 'kr ',
  DKK: 'kr ',
  NOK: 'kr ',
  HKD: 'HK$',
  MXN: 'MX$',
  BRL: 'R$',
  CAD: 'CA$',
  AUD: 'A$',
};

/**
 * Cuerpo del popover de «Alerta de precio»: selector de tipo, objetivo y
 * envío. Carga diferido al abrir el popover (ver QuickAlertButton).
 */
export default function QuickAlertPopoverBody({ ticker, currency = 'USD' }: { ticker: string; currency?: string }) {
  const t = useT();
  const { formatMoney, parseLocalizedNumber } = useFormat();
  const locale = useLocale();
  const hydrated = useSyncExternalStore(subscribeHydration, () => true, () => false);
  const symbol = CURRENCY_SYMBOL[currency] ?? `${currency} `;
  const [type, setType] = useState<AlertType>('price_above');
  const [price, setPrice] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const alertRef = useRef<HTMLParagraphElement>(null);
  // Reintentar desde el toast debe crear con los valores actuales, no los del
  // render que falló (el usuario pudo editarlos entre el fallo y Reintentar).
  const createRef = useRef<() => Promise<void>>(async () => {});

  // Foco al error: al importe cuando existe, si no a la propia alerta.
  useEffect(() => {
    if (!error) return;
    const field = document.getElementById('quick-alert-value');
    (field ?? alertRef.current)?.focus();
  }, [error]);

  const meta = ALERT_TYPES.find((item) => item.value === type) ?? ALERT_TYPES[0];
  const metaLabel = t(meta.labelKey);
  const metaPlaceholder = meta.placeholderKey ? t(meta.placeholderKey) : '';
  const numericValue = parseLocalizedNumber(price);

  const onCreate = async () => {
    // El Reintentar del toast puede llegar con una creación en curso.
    if (busy) return;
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
    setError(null);
    setBusy(true);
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
      toast.success(
        meta.needsValue
          ? t('alerts.quick.createdValue', { ticker, label: metaLabel.toLowerCase(), value: type === 'price_change' ? `${value}%` : formatMoney(Number(value), currency) })
          : t('alerts.quick.createdSimple', { ticker, label: metaLabel }),
      );
      setPrice('');
    } catch (cause) {
      // Aviso siempre visible junto al campo; el toast solo cuando aporta una acción (Reintentar/Recargar) o es informativo.
      setError(getFriendlyErrorMessage(cause, { locale }));
      const kind = classifyError(cause);
      if (kind === 'offline' || kind === 'stale' || kind === 'duplicate') {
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
      <Select value={type} onValueChange={(value: AlertType) => { setType(value); setError(null); }}>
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
        <Input
          id="quick-alert-value"
          value={price}
          onChange={(e) => { setPrice(e.target.value); setError(null); }}
          // type="text" (no "number"): Chrome rechaza la coma decimal en
          // inputs numéricos y parseLocalizedNumber ya tolera "8,5" es-ES.
          type="text"
          inputMode="decimal"
          placeholder={meta.needsValue && type !== 'price_change' ? `${metaPlaceholder} ${symbol}` : metaPlaceholder}
          aria-label={type === 'price_change' ? t('alerts.quick.changeAria') : t('alerts.quick.priceAria', { currency })}
          aria-invalid={Boolean(error)}
          aria-describedby={error ? 'quick-alert-error' : undefined}
          className="h-11 w-full bg-surface-1 text-base sm:h-9 sm:text-sm"
        />
      ) : null}
      {error ? (
        <p id="quick-alert-error" role="alert" tabIndex={-1} ref={alertRef} className="text-xs text-amber-300">{error}</p>
      ) : null}
      <div className="flex items-center gap-2">
        <Button size="sm" variant="outline" onClick={onCreate} disabled={busy || !hydrated} aria-busy={busy} className="min-h-[44px] flex-1 gap-1.5 px-4 text-sm sm:min-h-0 sm:h-9">
          {busy ? <Loader2 aria-hidden="true" className="h-4 w-4 animate-spin" /> : <BellPlus aria-hidden="true" className="h-4 w-4" />}
          {t('alerts.quick.create')}
        </Button>
        <Button size="sm" variant="ghost" asChild className="min-h-[44px] px-4 text-sm text-gray-300 sm:min-h-0 sm:h-9">
          <Link href={deepLink}>{t('alerts.quick.viewAlerts')}</Link>
        </Button>
      </div>
    </div>
  );
}
