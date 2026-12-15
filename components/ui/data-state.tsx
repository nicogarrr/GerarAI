import type { ReactNode } from 'react';
import { AlertTriangle, Inbox, RefreshCcw } from 'lucide-react';

import { Button } from '@/components/ui/button';
import { EmptyState } from '@/components/ui/empty-state';
import { ErrorState } from '@/components/ui/error-state';
import { BeginnerNote } from '@/components/ui/experience-mode';
import { Skeleton } from '@/components/ui/skeleton';
import { createFormatters } from '@/lib/format';
import { createTranslator } from '@/lib/i18n/translate';
import { DEFAULT_LOCALE, type Locale } from '@/lib/i18n/locale';
import type { TranslationKey } from '@/lib/i18n/t';
import {
  ageAmount,
  classifyDataAge,
  parseProvenance,
  type AgeUnit,
  type DataProvenance,
} from '@/lib/ui/data-age';
import { cn } from '@/lib/utils';

/**
 * Estado único de una sección con datos: cargando, error, vacío o dato
 * viejo. Cada estado tiene forma y texto propios para que nunca se
 * confundan entre sí:
 * - «cargando» es un esqueleto con aviso accesible, no un vacío;
 * - «error» dice que la lectura falló y ofrece reintento, no «sin datos»;
 * - «vacío» dice qué falta y cuál es el primer paso;
 * - «viejo» pinta el aviso ENCIMA del dato guardado (que sigue visible),
 *   con su procedencia y antigüedad, y reintento.
 * En modo principiante cada estado añade una frase en lenguaje llano de
 * qué significa y qué hacer; en avanzado, solo el hecho y la acción.
 */

const AGE_KEYS: Record<AgeUnit, { one: TranslationKey; other: TranslationKey }> = {
  minute: { one: 'ui.dataState.age.minuteOne', other: 'ui.dataState.age.minuteOther' },
  hour: { one: 'ui.dataState.age.hourOne', other: 'ui.dataState.age.hourOther' },
  day: { one: 'ui.dataState.age.dayOne', other: 'ui.dataState.age.dayOther' },
  month: { one: 'ui.dataState.age.monthOne', other: 'ui.dataState.age.monthOther' },
  year: { one: 'ui.dataState.age.yearOne', other: 'ui.dataState.age.yearOther' },
};

const PROVENANCE_KEYS: Record<DataProvenance, TranslationKey> = {
  official: 'ui.dataState.provenance.official',
  inferred: 'ui.dataState.provenance.inferred',
  'no-data': 'ui.dataState.provenance.noData',
  unknown: 'ui.dataState.provenance.unknown',
};

const PROVENANCE_CLASSES: Record<DataProvenance, string> = {
  official: 'border-teal-800/70 bg-teal-950/40 text-teal-300',
  inferred: 'border-gray-700/70 bg-gray-800/30 text-gray-400',
  'no-data': 'border-gray-700 bg-surface-2/80 text-gray-400',
  unknown: 'border-gray-700 bg-surface-2/80 text-gray-400',
};

export type ProvenanceLineProps = {
  locale?: Locale;
  /** Nombre legible de la fuente («SEC», «extracto IBKR»…), si consta. */
  source?: string | null;
  /** Etiqueta del motor (OFICIAL/INFERIDO/SIN_DATOS) o ya normalizada. */
  provenance?: string | DataProvenance | null;
  /** Fecha del dato (ISO o Date). Sin fecha válida se declara que no consta. */
  asOf?: string | Date | null;
  /** Umbral a partir del cual el dato se declara viejo. */
  staleAfterMs?: number;
  /** Enlace a la fuente, solo si es https (lo demás no se enlaza). */
  href?: string | null;
  /** Explicación llana en modo principiante (una vez por sección, no por fila). */
  explain?: boolean;
  /** Reloj inyectable para tests; por defecto, ahora. */
  now?: Date;
  className?: string;
};

/**
 * Procedencia + antigüedad en una línea: «OFICIAL · Fuente: SEC · Datos
 * del 3 dic 2026 · hace 11 días · Dato antiguo». La fecha exacta y la
 * antigüedad van siempre juntas; lo que no consta se dice, no se omite
 * en silencio ni se inventa.
 */
export function ProvenanceLine({
  source,
  locale = DEFAULT_LOCALE,
  provenance,
  asOf,
  staleAfterMs,
  href,
  explain = false,
  now,
  className,
}: ProvenanceLineProps) {
  const t = createTranslator(locale);
  const fmt = createFormatters(locale);
  const kind = parseProvenance(provenance);
  const age = classifyDataAge(asOf, now ?? new Date(), staleAfterMs);
  const sourceText = source?.trim() ? source.trim() : null;
  const safeHref = href && /^https:\/\//.test(href) ? href : null;

  let ageText: string;
  if (age.state === 'unknown') {
    ageText = t('ui.dataState.ageUnknown');
  } else if (age.state === 'future') {
    ageText = t('ui.dataState.ageFuture');
  } else {
    const { value, unit } = ageAmount(age.ageMs);
    ageText = value === 0
      ? t('ui.dataState.ageNow')
      : t(AGE_KEYS[unit][value === 1 ? 'one' : 'other'], { n: value });
  }

  return (
    <div className={className}>
      <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-gray-500">
        {provenance !== undefined && provenance !== null ? (
          <span
            className={cn(
              'inline-flex items-center rounded-full border px-2 py-0.5 font-semibold tracking-wide',
              PROVENANCE_CLASSES[kind],
            )}
          >
            {t(PROVENANCE_KEYS[kind])}
          </span>
        ) : null}
        <span>
          {sourceText
            ? t('ui.dataState.source', { source: sourceText })
            : t('ui.dataState.sourceUnknown')}
          {safeHref ? (
            <>
              {' '}
              <a
                className="font-medium text-teal-300 underline underline-offset-2 hover:text-teal-200"
                href={safeHref}
                rel="noreferrer"
                target="_blank"
              >
                {t('ui.dataState.sourceLink')}
              </a>
            </>
          ) : null}
        </span>
        {age.state !== 'unknown' && asOf ? (
          <span>{t('ui.dataState.asOf', { date: fmt.formatUserDate(asOf) })}</span>
        ) : null}
        <span>{ageText}</span>
        {age.state === 'stale' ? (
          <span className="inline-flex items-center gap-1 font-semibold text-gray-400">
            <AlertTriangle aria-hidden className="h-3.5 w-3.5" />
            {t('ui.dataState.staleBadge')}
          </span>
        ) : null}
      </p>
      {explain ? (
        <BeginnerNote className="mt-1 text-xs leading-5 text-gray-500">
          {t('ui.dataState.provenanceHint')}
        </BeginnerNote>
      ) : null}
    </div>
  );
}

type DataStateBase = {
  locale?: Locale;
  title?: string;
  description?: ReactNode;
  /** Acción principal (reintento o primer paso) ya construida. */
  action?: ReactNode;
  className?: string;
};

export type DataStateProps =
  | (DataStateBase & { kind: 'loading' })
  | (DataStateBase & { kind: 'error'; onRetry?: () => void })
  | (DataStateBase & { kind: 'empty' })
  | (DataStateBase & {
      kind: 'stale';
      provenance?: ProvenanceLineProps;
      onRetry?: () => void;
    });

export function DataState(props: DataStateProps) {
  const { kind, title, description, action, className, locale = DEFAULT_LOCALE } = props;
  const t = createTranslator(locale);

  if (kind === 'loading') {
    return (
      <div aria-busy="true" className={cn('rounded-xl border border-gray-800 bg-surface-1/60 p-6', className)}>
        <span className="sr-only" role="status">{title ?? t('ui.dataState.loading')}</span>
        <div aria-hidden className="space-y-3">
          <Skeleton className="h-5 w-48 max-w-full" />
          <Skeleton className="h-4 w-full" />
          <Skeleton className="h-4 w-2/3" />
        </div>
        {description ? <p className="mt-4 text-sm text-gray-400">{description}</p> : null}
        <BeginnerNote className="mt-2 text-sm leading-6 text-gray-500">
          {t('ui.dataState.loadingHint')}
        </BeginnerNote>
      </div>
    );
  }

  if (kind === 'error') {
    const retry = action ?? (props.onRetry ? (
      <Button className="min-h-[44px]" onClick={props.onRetry} type="button">
        <RefreshCcw aria-hidden className="h-4 w-4" />
        {t('common.actions.retry')}
      </Button>
    ) : undefined);
    return (
      <div className={className}>
        <ErrorState
          action={retry}
          description={description ?? t('ui.dataState.errorHint')}
          title={title ?? t('ui.dataState.errorTitle')}
        />
        <BeginnerNote className="mt-2 text-sm leading-6 text-gray-500">
          {t('ui.dataState.errorBeginnerHint')}
        </BeginnerNote>
      </div>
    );
  }

  if (kind === 'empty') {
    return (
      <div className={className}>
        <EmptyState
          action={action}
          description={description ?? t('ui.dataState.emptyHint')}
          icon={Inbox}
          title={title ?? t('ui.dataState.emptyTitle')}
        />
        <BeginnerNote className="mt-2 text-center text-sm leading-6 text-gray-500">
          {t('ui.dataState.emptyBeginnerHint')}
        </BeginnerNote>
      </div>
    );
  }

  const retry = action ?? (props.onRetry ? (
    <Button className="min-h-[44px]" onClick={props.onRetry} type="button">
      <RefreshCcw aria-hidden className="h-4 w-4" />
      {t('common.actions.retry')}
    </Button>
  ) : undefined);
  return (
    <div
      className={cn(
        'flex flex-col items-start gap-3 rounded-xl border border-gray-700/60 bg-gray-800/20 p-4 text-sm sm:p-5',
        className,
      )}
      role="status"
    >
      <p className="flex items-center gap-2 font-semibold text-gray-300">
        <AlertTriangle aria-hidden className="h-4 w-4 shrink-0" />
        {title ?? t('ui.dataState.staleTitle')}
      </p>
      <p className="leading-6 text-gray-300">{description ?? t('ui.dataState.staleHint')}</p>
      {props.provenance ? <ProvenanceLine {...props.provenance} locale={locale} /> : null}
      <BeginnerNote className="text-sm leading-6 text-gray-400">
        {t('ui.dataState.staleBeginnerHint')}
      </BeginnerNote>
      {retry ? <div className="flex flex-wrap items-center gap-3">{retry}</div> : null}
    </div>
  );
}
