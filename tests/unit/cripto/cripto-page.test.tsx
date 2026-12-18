// La página es un server component traducido con getT(): lib/i18n/server lee
// la cookie de locale vía next/headers; sin cookie el locale es «es».
const state = vi.hoisted(() => ({ locale: 'es' as 'es' | 'en', refresh: vi.fn() }));
vi.mock('next/headers', () => ({ cookies: async () => ({ get: (name: string) => name === 'gerarai_locale' ? { value: state.locale } : undefined }), headers: async () => new Headers() }));
vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh: state.refresh }) }));
import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const getCriptoSentiment = vi.fn();
const getCriptoMarket = vi.fn();
const getCriptoSenales = vi.fn();
const getCriptoInforme = vi.fn();
vi.mock('@/lib/actions/cripto.actions', () => ({
    getCriptoSentiment: (...a: unknown[]) => getCriptoSentiment(...a),
    getCriptoMarket: (...a: unknown[]) => getCriptoMarket(...a),
    getCriptoSenales: (...a: unknown[]) => getCriptoSenales(...a),
    getCriptoInforme: (...a: unknown[]) => getCriptoInforme(...a),
}));

import CriptoPage from '@/app/(root)/cripto/page';
import { t } from '@/lib/i18n/t';
import { LocaleProvider } from '@/lib/i18n/client';
import { AppError } from '@/lib/types/errors';

const fngOk = (over: object = {}) => ({
    status: 'ok',
    indicators: [{
        id: 'fng_cripto', nombre: 'x', unidad: 'x', fuente: 'alternative.me',
        fuente_url: 'https://alternative.me/crypto/fear-and-greed-index/',
        territorio: 'Global', actualizado: '2026-12-08', valor: 7,
        periodo: '2026-12-08', periodo_texto: 'x', clasificacion: 'Extreme Fear',
        estado: 'ok', aviso: null, ...over,
    }],
});

const marketOk = () => ({
    status: 'ok',
    fuente: 'Kraken', fuente_url: 'https://www.kraken.com/prices',
    contraste: 'Coinbase Exchange', contraste_url: 'https://exchange.coinbase.com/markets',
    leido: '2026-12-10T00:00:00+00:00', fuente_caida: false, aviso: null as string | null,
    items: [
        { simbolo: 'BTC', nombre: 'Bitcoin', rank: 1 as number | null, precio_usd: 50266.2 as number | null, precio_procedencia: 'OFICIAL',
          volumen_usd_24h: 427787296.53 as number | null, volumen_procedencia: 'INFERIDO',
          precio_contraste_usd: 50271.47 as number | null, divergencia_pct: 0.01, estado: 'ok', aviso: null as string | null },
        { simbolo: 'ETH', nombre: 'Ethereum', rank: 2 as number | null, precio_usd: 1505.48 as number | null, precio_procedencia: 'OFICIAL',
          volumen_usd_24h: 95868536.1 as number | null, volumen_procedencia: 'INFERIDO',
          precio_contraste_usd: 1505.07 as number | null, divergencia_pct: -0.027, estado: 'ok', aviso: null as string | null },
    ],
});

beforeEach(() => {
    state.locale = 'es';
    state.refresh.mockReset();
    getCriptoSentiment.mockReset();
    getCriptoSentiment.mockResolvedValue({ status: 'unavailable', indicators: [] });
    getCriptoMarket.mockReset();
    getCriptoMarket.mockResolvedValue({ status: 'unavailable', items: [], leido: null });
    getCriptoSenales.mockReset();
    getCriptoSenales.mockResolvedValue({ senales: [], limite: 50, devueltas: 0 });
    getCriptoInforme.mockReset();
    getCriptoInforme.mockResolvedValue({ abiertos: 0, cerrados: 0, pnl_total_pct: null, pnl_medio_pct: null, win_rate_pct: null, por_tipo: [] });
});

describe('/cripto con Fear & Greed', () => {
    it('con dato: valor, clasificacion en español, fuente y fecha visibles', async () => {
        getCriptoSentiment.mockResolvedValue(fngOk());
        const { container } = render(await CriptoPage());
        expect(screen.getByRole('heading', { level: 1 }).textContent).toBe('Cripto');
        expect(screen.getByText('7')).toBeInTheDocument();
        expect(screen.getByText('Miedo extremo')).toBeInTheDocument();
        expect(container.textContent).toContain('índice de 0 (miedo extremo) a 100 (codicia extrema)');
        const link = screen.getByRole('link', { name: 'Fuente: alternative.me (Fear & Greed Index)' });
        expect(link).toHaveAttribute('href', 'https://alternative.me/crypto/fear-and-greed-index/');
    });
    it('sin dato de sentimiento: avisa y no inventa cifra', async () => {
        render(await CriptoPage());
        expect(screen.getAllByRole('status').length).toBeGreaterThan(0);
        expect(screen.queryByRole('link', { name: /alternative.me/ })).toBeNull();
    });
    it('la accion falla (backend caido): seccion no_disponible, sin cifra', async () => {
        getCriptoSentiment.mockRejectedValue(new Error('down'));
        render(await CriptoPage());
        expect(screen.getByText(t('markets.cripto.fngLoadError'))).toBeInTheDocument();
    });
    it('mercado sin datos de Kraken: avisa y no muestra cifras de mercado', async () => {
        getCriptoSentiment.mockResolvedValue(fngOk());
        const { container } = render(await CriptoPage());
        expect(screen.getByText(t('markets.cripto.marketUnavailable'))).toBeInTheDocument();
        expect(container.textContent).not.toMatch(/[$€]\s?\d/);
    });
    it('la accion de mercado falla: el sentimiento sigue y el mercado avisa', async () => {
        getCriptoSentiment.mockResolvedValue(fngOk());
        getCriptoMarket.mockRejectedValue(new Error('down'));
        render(await CriptoPage());
        expect(screen.getByText('7')).toBeInTheDocument();
        expect(screen.getByText(t('markets.cripto.marketLoadError'))).toBeInTheDocument();
    });
    it.each([
        ['es', 'Sentimiento cripto (Fear & Greed)', 'Mercado cripto',
            'No se pudo cargar el sentimiento cripto ahora mismo.', 'No se pudo cargar el mercado cripto ahora mismo.',
            'Sin datos de alternative.me ahora mismo. No se muestra ninguna cifra.',
            'Sin datos de Kraken ahora mismo. No se muestra ninguna cifra.', 'Reintentar'],
        ['en', 'Crypto sentiment (Fear & Greed)', 'Crypto market',
            'Crypto sentiment could not be loaded right now.', 'The crypto market could not be loaded right now.',
            'No alternative.me data right now. No figure is shown.', 'No Kraken data right now. No figure is shown.', 'Retry'],
    ] as const)('un fallo interno no se atribuye a las fuentes (%s)', async (locale, sentimentTitle, marketTitle, sentimentError, marketError, sentimentEmpty, marketEmpty, retry) => {
        state.locale = locale;
        const outage = new AppError('synthetic 503 internal detail', 'RESEARCH_API_ERROR', 503);
        getCriptoSentiment.mockRejectedValueOnce(outage);
        getCriptoMarket.mockRejectedValueOnce(outage);
        const failed = render(await CriptoPage());
        for (const [section, expected, absent] of [[sentimentTitle, sentimentError, sentimentEmpty], [marketTitle, marketError, marketEmpty]]) {
            const status = within(screen.getByRole('region', { name: section })).getByRole('status');
            expect(status).toHaveTextContent(expected);
            expect(status).not.toHaveTextContent(absent);
            expect(status).not.toHaveTextContent(outage.message);
            expect(within(status).getByRole('link', { name: retry })).toHaveAttribute('href', '/cripto');
        }
        failed.unmount();
        render(await CriptoPage()); // el motor sí responde y confirma que no hay datos
        for (const [section, expected, absent] of [[sentimentTitle, sentimentEmpty, sentimentError], [marketTitle, marketEmpty, marketError]]) {
            const status = within(screen.getByRole('region', { name: section })).getByRole('status');
            expect(status).toHaveTextContent(expected);
            expect(status).not.toHaveTextContent(absent);
        }
    });
    it('mercado con datos: ranking, fuente, contraste y hora de lectura visibles', async () => {
        getCriptoMarket.mockResolvedValue(marketOk());
        const { container } = render(await CriptoPage());
        expect(screen.getByText('1. Bitcoin (BTC)')).toBeInTheDocument();
        expect(screen.getByText('2. Ethereum (ETH)')).toBeInTheDocument();
        expect(container.textContent).toContain('50.266,20');
        expect(container.textContent).toContain('50.271,47');
        expect(container.textContent).toContain('Leído el');
        // Hora del usuario (Madrid), no UTC forzado: la lectura de las
        // 00:00 UTC se lee 01:00, como en Mercados/Hoy.
        expect(container.textContent).not.toContain('(UTC)');
        expect(container.textContent).toContain('01:00:00');
        expect(container.textContent).toContain('inferido');
        expect(screen.getByRole('link', { name: 'Fuente: Kraken' })).toHaveAttribute('href', 'https://www.kraken.com/prices');
        expect(screen.getByRole('link', { name: 'Contraste: Coinbase Exchange' })).toBeInTheDocument();
        expect(container.textContent).not.toMatch(/coingecko/i);
    });
    it('mercado restringido a uso personal: lo dice y no muestra cifras', async () => {
        getCriptoMarket.mockResolvedValue({ status: 'restricted', items: [], leido: null });
        const { container } = render(await CriptoPage());
        expect(screen.getByText(t('markets.cripto.marketRestricted'))).toBeInTheDocument();
        expect(container.textContent).not.toMatch(/[$€]\s?\d/);
    });
    it('mercado desfasado: lo dice con la hora y no muestra cifras', async () => {
        getCriptoMarket.mockResolvedValue({ status: 'partial', items: [], leido: '2026-12-10T00:00:00+00:00' });
        const { container } = render(await CriptoPage());
        expect(container.textContent).toContain('Dato desfasado: la última lectura es del');
        expect(container.textContent).not.toMatch(/[$€]\s?\d/);
    });
    it('moneda sin dato en Kraken: sin cifra y sin puesto; Coinbase caido avisa', async () => {
        const m = marketOk();
        m.items[1] = { ...m.items[1], rank: null, precio_usd: null, volumen_usd_24h: null, estado: 'sin_datos', aviso: 'x' };
        m.items[0].precio_contraste_usd = null;
        m.aviso = 'Coinbase no responde: sin precio de contraste.';
        getCriptoMarket.mockResolvedValue(m);
        render(await CriptoPage());
        expect(screen.getByText(t('markets.cripto.marketNoFigure'))).toBeInTheDocument();
        expect(screen.getByText(t('markets.cripto.marketNoContrastNote'))).toBeInTheDocument();
        expect(screen.getByText('Ethereum (ETH)')).toBeInTheDocument();
    });
    it.each([
        ['es', 'Hay precio de contraste de Coinbase para algunas monedas, no para todas.', 'sin contraste', '50.271,47'],
        ['en', 'Coinbase cross-check prices are available for some coins, not all.', 'no cross-check', '50,271.47'],
    ] as const)('el aviso y las filas distinguen cobertura parcial de Coinbase (%s)', async (locale, note, unavailable, formatted) => {
        state.locale = locale;
        const m = marketOk();
        m.status = 'partial';
        m.items[1].precio_contraste_usd = null;
        m.aviso = 'Coinbase no devuelve contraste para ETH: esas filas van sin precio de contraste.';
        getCriptoMarket.mockResolvedValue(m);
        render(await CriptoPage());
        const btc = screen.getByText('1. Bitcoin (BTC)').closest('li')!;
        const eth = screen.getByText('2. Ethereum (ETH)').closest('li')!;
        expect(within(btc).getByText((text) => text.includes(formatted))).toBeVisible();
        expect(within(eth).getByText(unavailable, { exact: true })).toBeVisible();
        expect(screen.getByText(note, { exact: true })).toBeVisible();
        expect(screen.queryByText(/Coinbase (?:no responde|is not responding)/i)).not.toBeInTheDocument();
    });
    it('una fila sin cifra Kraken no degrada la cobertura visible de Coinbase', async () => {
        const m = marketOk();
        m.status = 'partial';
        m.items[1] = { ...m.items[1], volumen_usd_24h: null, precio_contraste_usd: null };
        m.aviso = 'Coinbase no devuelve contraste para ETH: esas filas van sin precio de contraste.';
        getCriptoMarket.mockResolvedValue(m);
        render(await CriptoPage());
        expect(screen.getByText(t('markets.cripto.marketNoFigure'))).toBeVisible();
        expect(screen.queryByText(/Coinbase no responde|precio de contraste de Coinbase/)).not.toBeInTheDocument();
    });

    it('precio sin volumen: la fila va sin cifra y el conteo no la cuenta con datos', async () => {
        const m = marketOk();
        m.items[1] = { ...m.items[1], volumen_usd_24h: null };
        getCriptoMarket.mockResolvedValue(m);
        const { container } = render(await CriptoPage());
        expect(screen.getByText(t('markets.cripto.marketNoFigure'))).toBeInTheDocument();
        // 1 de 2 con datos (antes: 2 de 2 contando la fila sin cifra).
        expect(container.textContent).toContain(t('markets.cripto.marketCounts', {
            withData: 1,
            total: 2,
            without: t('markets.cripto.marketCountsWithout', { count: 1 }),
        }));
    });
    it('Kraken caido con cache: avisa de que se muestra la ultima lectura', async () => {
        const m = marketOk();
        m.status = 'partial';
        m.fuente_caida = true;
        m.aviso = 'Kraken no responde: se muestra la última lectura de las 00:00:00 UTC.';
        getCriptoMarket.mockResolvedValue(m);
        const { container } = render(await CriptoPage());
        expect(container.textContent).toContain('Kraken no responde: se muestra la última lectura del');
    });
    it('divergencia Kraken/Coinbase mayor del 1 %: se avisa en la fila', async () => {
        const m = marketOk();
        m.items[0] = { ...m.items[0], aviso: 'difieren' };
        getCriptoMarket.mockResolvedValue(m);
        render(await CriptoPage());
        expect(screen.getByText(t('markets.cripto.marketDivergence'))).toBeInTheDocument();
    });
});

describe('/cripto con senales e informe (paper trading)', () => {
    it('senal vigente: valor, umbral declarado, fuente y hora del dato visibles', async () => {
        getCriptoSenales.mockResolvedValue({
            senales: [{
                simbolo: 'BTC', tipo: 'rsi_sobreventa', estado: 'vigente',
                valor: '29.995', umbral: '30', fuente: 'kraken',
                ts_dato_utc: '2026-12-10T14:00:00', leido_utc: '2026-12-10T14:00:05',
            }],
            limite: 50, devueltas: 1,
        });
        render(await CriptoPage());
        expect(screen.getByText('Señales del escáner')).toBeInTheDocument();
        expect(screen.getByText('29,995')).toBeInTheDocument();
        expect(screen.getByText('Umbral declarado: 30')).toBeInTheDocument();
        expect(screen.getByText(/kraken/)).toBeInTheDocument();
    });

    it('senal desfasada: lo dice y NO muestra la cifra', async () => {
        getCriptoSenales.mockResolvedValue({
            senales: [{
                simbolo: 'BTC', tipo: 'rsi_sobreventa', estado: 'desfasado',
                valor: null, umbral: null, fuente: 'kraken',
                ts_dato_utc: '2026-12-10T08:00:00', leido_utc: '2026-12-10T08:00:05',
            }],
            limite: 50, devueltas: 1,
        });
        const { container } = render(await CriptoPage());
        expect(screen.getByText('Desfasado: no se muestra ninguna cifra.')).toBeInTheDocument();
        expect(container.textContent).not.toContain('29,995');
    });

    it('desfasado CON cifra vieja del backend: tampoco se muestra (doble guarda pineada)', async () => {
        // Superviviente 1: si el backend sirve valor pese a desfasado, la UI NO lo muestra.
        getCriptoSenales.mockResolvedValue({
            senales: [{
                simbolo: 'BTC', tipo: 'rsi_sobreventa', estado: 'desfasado',
                valor: '29.995', umbral: '30', fuente: 'kraken',
                ts_dato_utc: '2026-12-10T08:00:00', leido_utc: '2026-12-10T08:00:05',
            }],
            limite: 50, devueltas: 1,
        });
        const { container } = render(await CriptoPage());
        expect(screen.getByText('Desfasado: no se muestra ninguna cifra.')).toBeInTheDocument();
        expect(container.textContent).not.toContain('29,995');
        expect(container.textContent).not.toContain('Umbral declarado');
    });

    it('senales restringidas: lo dice y no muestra cifras', async () => {
        getCriptoSenales.mockResolvedValue({ status: 'restricted' });
        render(await CriptoPage());
        expect(screen.getByText(/Las señales cripto son de uso personal/)).toBeInTheDocument();
    });

    it('informe sin cerrados: contadores a cero y N/D, nunca un cero inventado', async () => {
        render(await CriptoPage());
        expect(screen.getByText('Paper trading (simulado)')).toBeInTheDocument();
        expect(screen.getAllByText('N/D').length).toBeGreaterThanOrEqual(2);
    });

    it('informe con cerrados: PnL medio y aciertos visibles', async () => {
        getCriptoInforme.mockResolvedValue({
            // Forma real del backend: Decimal con punto y 6 decimales.
            abiertos: 1, cerrados: 2, pnl_total_pct: '-1.608000', pnl_medio_pct: '-0.804000',
            win_rate_pct: '50.000000', por_tipo: [],
        });
        render(await CriptoPage());
        expect(screen.getByText('-0,80 %')).toBeInTheDocument();
        expect(screen.getByText('50,00 %')).toBeInTheDocument();
    });

    it('informe con muestra insuficiente: aviso visible y rendimientos N/D', async () => {
        getCriptoInforme.mockResolvedValue({
            abiertos: 1, cerrados: 2, pnl_total_pct: null, pnl_medio_pct: null,
            win_rate_pct: null, por_tipo: [],
            aviso: 'Muestra insuficiente: 2 trades cerrados; los rendimientos se muestran a partir de 30.',
        });
        const { container } = render(await CriptoPage());
        expect(screen.getByText('Muestra insuficiente: 2 operaciones cerradas. Los rendimientos se muestran a partir de 30.')).toBeInTheDocument();
        expect(container.textContent).not.toContain('-0,80 %');
        expect(container.textContent).not.toContain('50,00 %');
    });

    it('las acciones fallan (backend caido): las secciones avisan sin cifra', async () => {
        getCriptoSenales.mockRejectedValue(new Error('backend caido'));
        getCriptoInforme.mockRejectedValue(new Error('backend caido'));
        render(await CriptoPage());
        // Un fallo de carga no es un vacío: se declara como no disponible
        // con reintento, no como «todavía no hay» ni desapareciendo.
        expect(screen.getByText(/No se pudieron cargar las señales/)).toBeInTheDocument();
        expect(screen.getByText(/No se pudo cargar el paper trading/)).toBeInTheDocument();
        expect(screen.queryByText('Todavía no hay señales registradas.')).not.toBeInTheDocument();
        expect(screen.getAllByRole('link', { name: 'Reintentar' }).length).toBeGreaterThanOrEqual(2);
    });
});


describe('/cripto no convierte texto vacío ni otros formatos en cifras', () => {
    it.each(['', '  ', '0x10', '1,25'])('sirve N/D para un decimal inválido (%j) sin reinterpretarlo', async (input) => {
        getCriptoInforme.mockResolvedValue({ abiertos: 1, cerrados: 30, pnl_medio_pct: input, win_rate_pct: '0' });
        render(await CriptoPage());
        const paper = within(screen.getByRole('region', { name: 'Paper trading (simulado)' }));
        expect(paper.getByText(t('markets.cripto.paperAvgPnl')).nextElementSibling).toHaveTextContent(/^N\/D$/);
        expect(paper.getByText(t('markets.cripto.paperWinRate')).nextElementSibling).toHaveTextContent(/^0,00\s*%$/);
    });

    it('no muestra 0 en el escáner con valor vacío; conserva un valor cero explícito', async () => {
        const signal = { tipo: 'rsi_sobreventa', estado: 'vigente', umbral: '30', fuente: 'kraken',
            ts_dato_utc: '2026-12-10T14:00:00', leido_utc: '2026-12-10T14:00:05' };
        getCriptoSenales.mockResolvedValue({ senales: [
            { ...signal, simbolo: 'BTC', valor: ' ' },
            { ...signal, simbolo: 'ETH', valor: '0' },
        ] });
        render(await CriptoPage());
        const signals = within(screen.getByRole('region', { name: 'Señales del escáner' }));
        expect(within(signals.getByText(/^BTC:/).closest('li')!).getByText(t('common.na'))).toBeVisible();
        expect(signals.getByText(t('markets.cripto.signalsCounts', { vigentes: 1, total: 2 }))).toBeVisible();
        expect(within(signals.getByText(/^ETH:/).closest('li')!).getByText('0')).toBeInTheDocument();
    });
});


function rejected429(header: string | null) {
    return new AppError('Fixture limit', 'RESEARCH_API_ERROR', 429, { retryAfter: header, retryAfterSeconds: 60 });
}

describe('/cripto: el límite HTTP se muestra una vez y bloquea el reintento global', () => {
    it.each([
        ['es', 'Demasiadas peticiones', 'Reintentar en 7 s'],
        ['en', 'Too many requests', 'Retry in 7 s'],
    ] as const)('respeta Retry-After: 7 en %s, sin enlaces alternativos a toda la página', async (locale, title, retry) => {
        state.locale = locale;
        [getCriptoSentiment, getCriptoMarket, getCriptoSenales, getCriptoInforme].forEach((get) => get.mockRejectedValue(rejected429('7')));
        render(<LocaleProvider locale={locale}>{await CriptoPage()}</LocaleProvider>);
        const alert = within(screen.getByRole('alert'));
        expect(alert.getByRole('heading', { name: title })).toBeVisible();
        expect(alert.getByRole('button', { name: retry })).toBeDisabled();
        expect(screen.queryByRole('link', { name: /^(Reintentar|Retry)$/ })).not.toBeInTheDocument();
        expect(state.refresh).not.toHaveBeenCalled();
    });

    it('mezcla 429 y 503 sin confundirlos, conserva datos y respeta el plazo más largo', async () => {
        getCriptoSentiment.mockResolvedValue(fngOk());
        getCriptoMarket.mockRejectedValue(new AppError('Synthetic upstream offline', 'RESEARCH_API_ERROR', 503));
        getCriptoSenales.mockRejectedValue(rejected429('7'));
        getCriptoInforme.mockRejectedValue(rejected429('85'));
        render(await CriptoPage());
        expect(screen.getByText('Miedo extremo')).toBeVisible();
        expect(screen.getByText(t('markets.cripto.marketLoadError'))).toBeVisible();
        expect(screen.queryByText(t('markets.cripto.paperUnavailable'))).not.toBeInTheDocument();
        expect(screen.getByRole('button', { name: 'Reintentar en 85 s' })).toBeDisabled();
        expect(screen.queryByRole('link', { name: 'Reintentar' })).not.toBeInTheDocument();
    });

    it('acepta una fecha HTTP y sólo reintenta si el usuario pulsa tras la espera', async () => {
        getCriptoInforme.mockRejectedValue(rejected429(new Date(Date.now() + 7_500).toUTCString()));
        const page = await CriptoPage();
        vi.useFakeTimers();
        try {
            render(page);
            const button = screen.getByRole('button', { name: /^Reintentar en [78] s$/ });
            fireEvent.click(button);
            expect(state.refresh).not.toHaveBeenCalled();
            act(() => { vi.advanceTimersByTime(8_000); });
            expect(state.refresh).not.toHaveBeenCalled();
            fireEvent.click(screen.getByRole('button', { name: 'Reintentar' }));
            expect(state.refresh).toHaveBeenCalledTimes(1);
        } finally {
            vi.useRealTimers();
        }
    });

    it('aplica 60 s si no hay un plazo usable', async () => {
        getCriptoInforme.mockRejectedValue(rejected429('invalid'));
        render(await CriptoPage());
        expect(screen.getByRole('button', { name: 'Reintentar en 60 s' })).toBeDisabled();
    });

    it('no muestra un límite ante un rechazo 403/503', async () => {
        getCriptoMarket.mockRejectedValue(new AppError('Synthetic restriction', 'RESEARCH_API_ERROR', 403));
        getCriptoInforme.mockRejectedValue(new AppError('Synthetic outage', 'RESEARCH_API_ERROR', 503));
        render(await CriptoPage());
        expect(screen.queryByRole('alert')).not.toBeInTheDocument();
        expect(screen.getByText(t('markets.cripto.paperUnavailable'))).toBeVisible();
    });
});

describe('/cripto: aviso del informe de simulación', () => {
    it('traduce el aviso real del motor conservando los dos conteos, sin inventar resultados', async () => {
        state.locale = 'en';
        getCriptoInforme.mockResolvedValue({ abiertos: 1, cerrados: 3, pnl_medio_pct: null, win_rate_pct: null,
            aviso: 'Muestra insuficiente: 3 trades cerrados; los rendimientos se muestran a partir de 30.' });
        render(await CriptoPage());
        const paper = within(screen.getByRole('region', { name: 'Paper trading (simulated)' }));
        expect(paper.getByText('Insufficient sample. Closed trades: 3. Performance is shown once 30 trades have closed.')).toBeVisible();
        expect(paper.queryByText(/Muestra insuficiente/)).not.toBeInTheDocument();
        expect(paper.getByText('Win rate').nextElementSibling).toHaveTextContent(/^N\/D$/);
    });
});
