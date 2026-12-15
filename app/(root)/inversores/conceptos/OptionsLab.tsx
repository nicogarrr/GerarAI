'use client';

/**
 * Recorrido interactivo de opciones (educación, cifras hipotéticas).
 * Construye sobre el gráfico estático anterior de OptionPayoff: mismo
 * ejemplo (strike 100, prima 5) pero manipulable, con griegas en llano,
 * errores que arruinan y simulador paper sin dinero real.
 * El multiplicador y el intrínseco del simulador reutilizan las reglas
 * puras de lib/paper-trading/options (contrato estándar = 100 acciones).
 */
import { useMemo, useState } from 'react';
import Link from 'next/link';
import { useFormat, useT } from '@/lib/i18n/client';
import {
  blackScholes,
  breakEven,
  intrinsicPerShare,
  maxGainPerShare,
  maxLossPerShare,
  payoffPerShare,
  type OptionKind,
  type OptionSide,
} from '@/lib/options-education/model';
import { STANDARD_MULTIPLIER } from '@/lib/paper-trading/options';

const PAPER_CASH = 10_000;

type PaperPosition = { kind: OptionKind; side: OptionSide; strike: number; premium: number };

export function OptionsLab() {
  const t = useT();
  const { formatMoney, formatNumber } = useFormat();
  const [kind, setKind] = useState<OptionKind>('call');
  const [side, setSide] = useState<OptionSide>('long');
  const [strike, setStrike] = useState(100);
  const [premium, setPremium] = useState(5);
  const [spot, setSpot] = useState(110);
  const [days, setDays] = useState(30);
  const [iv, setIv] = useState(30);
  const [paper, setPaper] = useState<PaperPosition | null>(null);

  const money = (v: number) => formatMoney(v, 'USD');
  const signed = (v: number) => formatMoney(v, 'USD', { signDisplay: 'always' });
  const input = { kind, side, strike, premium };
  const result = payoffPerShare(input, spot);
  const be = breakEven(input);
  const maxLoss = maxLossPerShare(input);
  const maxGain = maxGainPerShare(input);
  const sign = side === 'long' ? 1 : -1;
  const bs = blackScholes({ kind, spot, strike, daysToExpiry: days, impliedVol: iv / 100 });
  const crushBefore = blackScholes({ kind: 'call', spot: 100, strike: 100, daysToExpiry: 30, impliedVol: 0.6 });
  const crushAfter = blackScholes({ kind: 'call', spot: 100, strike: 100, daysToExpiry: 30, impliedVol: 0.3 });

  const chart = useMemo(() => {
    const xMin = Math.max(0, strike * 0.4);
    const xMax = strike * 1.6;
    const samples = Array.from({ length: 41 }, (_, i) => xMin + ((xMax - xMin) * i) / 40);
    const values = samples.map((s) => payoffPerShare(input, s));
    const yMax = Math.max(...values, premium) * 1.15;
    const yMin = Math.min(...values, -premium) * 1.15;
    const px = (s: number) => 44 + ((s - xMin) / (xMax - xMin)) * 372;
    const py = (v: number) => 16 + ((yMax - v) / (yMax - yMin)) * 168;
    return {
      xMin,
      xMax,
      points: samples.map((s, i) => `${px(s).toFixed(1)},${py(values[i]).toFixed(1)}`).join(' '),
      zeroY: py(0),
      beX: px(Math.min(Math.max(be, xMin), xMax)),
      spotX: px(Math.min(Math.max(spot, xMin), xMax)),
      spotY: py(result),
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [kind, side, strike, premium, spot]);

  const paperValuePerShare = paper
    ? days === 0
      ? intrinsicPerShare(paper.kind, paper.strike, spot)
      : blackScholes({ kind: paper.kind, spot, strike: paper.strike, daysToExpiry: days, impliedVol: iv / 100 }).price
    : 0;
  const paperSide = paper?.side === 'short' ? -1 : 1;
  const paperPnl = paper ? paperSide * (paperValuePerShare - paper.premium) * STANDARD_MULTIPLIER : 0;

  const toggle = (active: boolean) =>
    `min-h-11 flex-1 rounded-full border px-3 py-2 text-sm font-medium ${
      active ? 'border-lime-300 bg-lime-300/10 text-lime-200' : 'border-gray-700 text-gray-300'
    }`;
  const slider = (
    id: string,
    label: string,
    value: number,
    set: (v: number) => void,
    min: number,
    max: number,
    step: number,
    display: string,
  ) => (
    <div className="flex flex-col gap-1">
      <label htmlFor={id} className="flex items-baseline justify-between text-sm text-gray-300">
        <span>{label}</span>
        <span className="font-medium text-gray-100">{display}</span>
      </label>
      <input
        id={id}
        type="range"
        min={min}
        max={max}
        step={step}
        value={value}
        onChange={(e) => set(Number(e.target.value))}
        className="min-h-11 w-full accent-lime-300"
      />
    </div>
  );
  const stat = (label: string, value: string, tone = 'text-gray-100') => (
    <div className="rounded-xl border border-gray-800 bg-surface-2 p-3">
      <p className="text-xs text-gray-400">{label}</p>
      <p className={`mt-1 text-base font-semibold ${tone}`}>{value}</p>
    </div>
  );
  const greek = (title: string, value: string, body: string) => (
    <div className="rounded-xl border border-gray-800 bg-surface-2 p-4">
      <p className="text-sm font-medium text-gray-100">{title}</p>
      <p className="mt-1 text-xl font-semibold text-lime-200">{value}</p>
      <p className="mt-2 text-sm leading-6 text-gray-400">{body}</p>
    </div>
  );
  const mistake = (title: string, body: string) => (
    <div className="rounded-xl border border-red-900/60 bg-red-950/20 p-4">
      <p className="text-sm font-medium text-red-200">{title}</p>
      <p className="mt-2 text-sm leading-6 text-gray-300">{body}</p>
    </div>
  );

  return (
    <div className="flex flex-col gap-8">
      <div role="note" className="rounded-2xl border border-gray-700/60 bg-gray-800/30 p-5">
        <h2 className="text-lg font-medium text-gray-300">{t('investors.optionsLab.riskTitle')}</h2>
        <p className="mt-2 text-sm leading-7 text-gray-200">{t('investors.optionsLab.riskBody')}</p>
        <p className="mt-2 text-xs text-gray-400">{t('investors.optionsLab.exampleNote')}</p>
      </div>

      <section aria-label={t('investors.optionsLab.stepsTitle')} className="flex flex-col gap-4">
        <h2 className="text-lg font-medium text-gray-100">{t('investors.optionsLab.stepsTitle')}</h2>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          {[
            [t('investors.optionsLab.step1Title'), t('investors.optionsLab.step1Body')],
            [t('investors.optionsLab.step2Title'), t('investors.optionsLab.step2Body')],
            [t('investors.optionsLab.step3Title'), t('investors.optionsLab.step3Body')],
            [t('investors.optionsLab.step4Title'), t('investors.optionsLab.step4Body')],
          ].map(([title, body]) => (
            <div key={title} className="rounded-xl border border-gray-800 bg-surface-2 p-4">
              <p className="text-sm font-medium text-gray-100">{title}</p>
              <p className="mt-2 text-sm leading-6 text-gray-400">{body}</p>
            </div>
          ))}
        </div>
        <p className="text-sm text-gray-400">
          <span className="text-lime-200">{t('investors.payoff.longCall')}</span>
          {' · '}
          <span className="text-blue-300">{t('investors.payoff.longPut')}</span>
        </p>
      </section>

      <section aria-label={t('investors.optionsLab.labTitle')} className="flex flex-col gap-4">
        <h2 className="text-lg font-medium text-gray-100">{t('investors.optionsLab.labTitle')}</h2>
        <p className="text-sm leading-7 text-gray-400">{t('investors.optionsLab.labIntro')}</p>
        <div className="flex flex-col gap-2 sm:flex-row">
          <button type="button" aria-pressed={kind === 'call' && side === 'long'} className={toggle(kind === 'call' && side === 'long')} onClick={() => { setKind('call'); setSide('long'); }}>
            {t('investors.optionsLab.longCall')}
          </button>
          <button type="button" aria-pressed={kind === 'put' && side === 'long'} className={toggle(kind === 'put' && side === 'long')} onClick={() => { setKind('put'); setSide('long'); }}>
            {t('investors.optionsLab.longPut')}
          </button>
          <button type="button" aria-pressed={kind === 'call' && side === 'short'} className={toggle(kind === 'call' && side === 'short')} onClick={() => { setKind('call'); setSide('short'); }}>
            {t('investors.optionsLab.shortCall')}
          </button>
          <button type="button" aria-pressed={kind === 'put' && side === 'short'} className={toggle(kind === 'put' && side === 'short')} onClick={() => { setKind('put'); setSide('short'); }}>
            {t('investors.optionsLab.shortPut')}
          </button>
        </div>
        {side === 'short' ? (
          <p role="alert" className="rounded-xl border border-red-800 bg-red-950/30 p-4 text-sm leading-6 text-red-100">
            {t('investors.optionsLab.shortWarning')}
          </p>
        ) : null}
        <div className="grid grid-cols-1 gap-x-6 sm:grid-cols-2">
          {slider('opt-strike', t('investors.optionsLab.strike'), strike, setStrike, 50, 150, 1, money(strike))}
          {slider('opt-premium', t('investors.optionsLab.premium'), premium, setPremium, 0.5, 20, 0.5, money(premium))}
          {slider('opt-spot', t('investors.optionsLab.spotAtExpiry'), spot, setSpot, 40, 170, 1, money(spot))}
          {slider('opt-days', t('investors.optionsLab.days'), days, setDays, 0, 180, 1, formatNumber(days, { maximumFractionDigits: 0 }))}
          {slider('opt-iv', t('investors.optionsLab.iv'), iv, setIv, 5, 120, 1, `${formatNumber(iv, { maximumFractionDigits: 0 })} %`)}
        </div>
        <svg role="img" aria-labelledby="opt-chart-title opt-chart-desc" viewBox="0 0 440 220" className="w-full max-w-xl">
          <title id="opt-chart-title">{t('investors.payoff.chartTitle')}</title>
          <desc id="opt-chart-desc">{t('investors.payoff.chartDesc')}</desc>
          <line x1="44" y1={chart.zeroY} x2="416" y2={chart.zeroY} stroke="#6b7280" />
          <line x1={chart.beX} y1="16" x2={chart.beX} y2="184" stroke="#93c5fd" strokeDasharray="4 4" />
          <polyline points={chart.points} fill="none" stroke={side === 'long' ? '#bef264' : '#fca5a5'} strokeWidth="3" />
          <circle cx={chart.spotX} cy={chart.spotY} r="5" fill="#f9fafb" />
          <g fill="#9ca3af" fontSize="12">
            <text x="44" y="204">{money(chart.xMin)}</text>
            <text x="368" y="204">{money(chart.xMax)}</text>
            <text x="150" y="218">{t('investors.payoff.axis')}</text>
          </g>
        </svg>
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-3">
          {stat(t('investors.optionsLab.resultAtSpot', { spot: money(spot) }), `${signed(result)} ${t('investors.optionsLab.perShare')}`, result >= 0 ? 'text-lime-200' : 'text-red-300')}
          {stat(t('investors.optionsLab.perContract'), signed(result * STANDARD_MULTIPLIER), result >= 0 ? 'text-lime-200' : 'text-red-300')}
          {stat(t('investors.optionsLab.breakEven'), money(be))}
          {stat(
            t('investors.optionsLab.maxLoss'),
            maxLoss === Infinity ? t('investors.optionsLab.unlimited') : `${money(maxLoss)} ${t('investors.optionsLab.perShare')} · ${money(maxLoss * STANDARD_MULTIPLIER)} ${t('investors.optionsLab.perContract')}`,
            'text-red-300',
          )}
          {stat(
            t('investors.optionsLab.maxGain'),
            maxGain === Infinity ? t('investors.optionsLab.unlimited') : `${money(maxGain)} ${t('investors.optionsLab.perShare')} · ${money(maxGain * STANDARD_MULTIPLIER)} ${t('investors.optionsLab.perContract')}`,
            'text-lime-200',
          )}
          {stat(t('investors.optionsLab.modelValue'), `${signed(sign * bs.price)} ${t('investors.optionsLab.perShare')}`)}
        </div>
        <p className="text-xs leading-5 text-gray-500">{t('investors.payoff.formula')}</p>
        <p className="text-xs leading-5 text-gray-500">{t('investors.optionsLab.modelNote')}</p>
      </section>

      <section aria-label={t('investors.optionsLab.greeksTitle')} className="flex flex-col gap-4">
        <h2 className="text-lg font-medium text-gray-100">{t('investors.optionsLab.greeksTitle')}</h2>
        <p className="text-sm leading-7 text-gray-400">{t('investors.optionsLab.greeksIntro')}</p>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          {greek(t('investors.optionsLab.deltaTitle'), formatNumber(sign * bs.delta, { minimumFractionDigits: 2, maximumFractionDigits: 2, signDisplay: 'always' }), t('investors.optionsLab.deltaBody'))}
          {greek(t('investors.optionsLab.thetaTitle'), `${signed(sign * bs.thetaPerDay)} / 1d`, t('investors.optionsLab.thetaBody'))}
          {greek(t('investors.optionsLab.vegaTitle'), `${signed(sign * bs.vegaPerPoint)} / +1 % IV`, t('investors.optionsLab.vegaBody'))}
          {greek(t('investors.optionsLab.gammaTitle'), formatNumber(sign * bs.gamma, { minimumFractionDigits: 3, maximumFractionDigits: 3, signDisplay: 'always' }), t('investors.optionsLab.gammaBody'))}
        </div>
        <div className="rounded-xl border border-gray-700/60 bg-gray-800/20 p-4">
          <p className="text-sm font-medium text-gray-300">{t('investors.optionsLab.ivCrushTitle')}</p>
          <p className="mt-2 text-sm leading-6 text-gray-300">
            {t('investors.optionsLab.ivCrushBody', { before: money(crushBefore.price), after: money(crushAfter.price) })}
          </p>
        </div>
      </section>

      <section aria-label={t('investors.optionsLab.mistakesTitle')} className="flex flex-col gap-4">
        <h2 className="text-lg font-medium text-gray-100">{t('investors.optionsLab.mistakesTitle')}</h2>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          {mistake(t('investors.optionsLab.mistake1Title'), t('investors.optionsLab.mistake1Body'))}
          {mistake(t('investors.optionsLab.mistake2Title'), t('investors.optionsLab.mistake2Body'))}
          {mistake(t('investors.optionsLab.mistake3Title'), t('investors.optionsLab.mistake3Body'))}
          {mistake(t('investors.optionsLab.mistake4Title'), t('investors.optionsLab.mistake4Body'))}
        </div>
      </section>

      <section aria-label={t('investors.optionsLab.paperTitle')} className="flex flex-col gap-4 rounded-2xl border border-gray-800 bg-surface-1 p-5">
        <h2 className="text-lg font-medium text-gray-100">{t('investors.optionsLab.paperTitle')}</h2>
        <p className="text-sm leading-7 text-gray-400">{t('investors.optionsLab.paperIntro')}</p>
        {!paper ? (
          <button
            type="button"
            className="min-h-11 self-start rounded-full bg-lime-300 px-5 py-2 text-sm font-semibold text-gray-900"
            onClick={() => setPaper({ kind, side, strike, premium })}
          >
            {t(side === 'short' ? 'investors.optionsLab.paperSell' : 'investors.optionsLab.paperBuy')}
          </button>
        ) : (
          <div className="flex flex-col gap-3">
            <p className="text-sm text-gray-200">
              {t(paper.side === 'short' ? 'investors.optionsLab.paperShortPosition' : 'investors.optionsLab.paperPosition', {
                kind: paper.side === 'short'
                  ? t(paper.kind === 'call' ? 'investors.optionsLab.shortCall' : 'investors.optionsLab.shortPut')
                  : t(paper.kind === 'call' ? 'investors.optionsLab.longCall' : 'investors.optionsLab.longPut'),
                strike: money(paper.strike),
                premium: money(paper.premium),
              })}
            </p>
            <div className="grid grid-cols-2 gap-3 lg:grid-cols-3">
              {stat(t('investors.optionsLab.paperCash'), money(PAPER_CASH - paperSide * paper.premium * STANDARD_MULTIPLIER))}
              {stat(t('investors.optionsLab.paperValue'), money(paperSide * paperValuePerShare * STANDARD_MULTIPLIER))}
              {stat(t('investors.optionsLab.paperPnl'), signed(paperPnl), paperPnl >= 0 ? 'text-lime-200' : 'text-red-300')}
            </div>
            {days === 0 ? (
              <p role="status" className="text-sm leading-6 text-gray-300">
                {paper.side === 'short'
                  ? t(paperValuePerShare === 0 ? 'investors.optionsLab.paperShortWorthless' : 'investors.optionsLab.paperShortItm')
                  : t(paperValuePerShare === 0 ? 'investors.optionsLab.paperExpiredWorthless' : 'investors.optionsLab.paperExpiredItm')}
              </p>
            ) : null}
            <button
              type="button"
              className="min-h-11 self-start rounded-full border border-gray-700 px-5 py-2 text-sm font-medium text-gray-200"
              onClick={() => setPaper(null)}
            >
              {t('investors.optionsLab.paperReset')}
            </button>
          </div>
        )}
        <p className="text-xs leading-5 text-gray-500">{t('investors.optionsLab.paperNote')}</p>
        <Link href="/paper-trading" className="text-sm text-teal-300 hover:underline">
          {t('investors.optionsLab.paperLink')}
        </Link>
      </section>
    </div>
  );
}
