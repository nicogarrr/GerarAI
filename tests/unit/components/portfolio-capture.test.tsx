import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import ImportImageButton from '@/components/portfolio/ImportImageButton';
import {
    captureBlockingFailures, captureDrafts, captureGrossExposurePct, capturePending, fieldConfidence,
    normalizeCapturePreview, type CapturePreview,
} from '@/lib/portfolio/capture-import';
import { createTranslator } from '@/lib/i18n/translate';
import { LocaleProvider } from '@/lib/i18n/client';

const es = createTranslator('es');
const en = createTranslator('en');

/**
 * Respuesta grabada con la forma de los fixtures de diseño
 * (fixtures/01-ibkr-ejemplo-anonimizado.json, cifras anonimizadas):
 * divisa del instrumento no visible, efectivo USD abreviado -5.30K,
 * %netliq con apalancamiento y residuo declarado. Sin red.
 */
const IBKR_RAW = {
    image_hash: 'b'.repeat(64),
    extraction: {
        broker: { id: 'interactive_brokers', label_raw: null, confidence: 0.93 },
        captured: { date: null, time_raw: '16:47' },
        base_currency: { value: null },
        positions: [
            { ticker: 'UBER', exchange: 'NYSE', currency: null, quantity: '15', price: null, avg_price: null, market_value: null, weight_pct_netliq: '29.64', pnl_pct: '-17.6', raw_text: 'UBER NYSE 15 29.64% -17.6%', confidence: { ticker: 0.99, quantity: 0.99 } },
            { ticker: 'ASTS', exchange: 'NASDAQ.NMS', currency: null, quantity: '279', price: null, avg_price: null, market_value: null, weight_pct_netliq: '218.88', pnl_pct: '-46.7', raw_text: 'ASTS NASDAQ.NMS 279 218.88% -46.7%', confidence: { ticker: 0.99, quantity: 0.62 } },
        ],
        cash: [
            { currency: 'EUR', amount: '700.85', exact: true, raw_text: 'EUR Efectivo 700.85' },
            { currency: 'USD', amount: '-5300', exact: false, raw_text: 'USD Efectivo -5.30K' },
        ],
        totals: { currency: null, total_value: '2839', positions_value: '7054.97', cash_total: '-4210', cash_total_exact: false },
        warnings_es: [],
    },
    checks: [
        { id: 'netliq-weights', verdict: 'pass', severity: 'blocking', detail: 'Σ%netliq × neto ≈ valor de mercado (dif. 0,51)' },
        { id: 'cash-total-vs-net', verdict: 'pass_with_residual', severity: 'blocking', detail: 'Residuo declarado -5,97 (-0,21 % del neto), sin ajuste' },
        { id: 'leverage-declared', verdict: 'pass', severity: 'info', detail: 'Exposición bruta 248,52 % del neto: margen' },
    ],
};
const IBKR_PREVIEW: CapturePreview = normalizeCapturePreview(IBKR_RAW);

vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh: vi.fn() }) }));
vi.mock('@/lib/actions/portfolio-image.actions', () => ({
    previewPortfolioImage: vi.fn(async () => ({ ok: true, data: { image_hash: 'a'.repeat(64), rows: [], message: '' } })),
    searchImageInstrument: vi.fn(async () => ({ ok: true, data: [] })),
    reviewPortfolioImage: vi.fn(async () => ({ ok: true, data: { review_id: 7, can_confirm: true, base_currency: 'EUR', already_imported: false, rows: [] } })),
    confirmPortfolioImage: vi.fn(async () => ({ ok: true, data: { status: 'imported', positions_imported: 2 } })),
}));
vi.mock('@/lib/actions/portfolio-capture.actions', () => ({
    previewCaptureImage: vi.fn(async () => ({ ok: true, data: IBKR_PREVIEW })),
}));
vi.mock('@/lib/actions/watchlist.actions', () => ({
    addToWatchlist: vi.fn(async () => ({ success: true })),
}));
vi.mock('@/lib/actions/llm-settings.actions', () => ({
    getLlmSettings: vi.fn(async () => ({
        source: 'tenant', status: 'tenant', provider: 'openai', model: 'gpt-4.1-mini',
        api_key_configured: true, providers: [{ id: 'openai', label: 'OpenAI' }],
    })),
}));
import { previewCaptureImage } from '@/lib/actions/portfolio-capture.actions';
import { confirmPortfolioImage, reviewPortfolioImage } from '@/lib/actions/portfolio-image.actions';
import { addToWatchlist } from '@/lib/actions/watchlist.actions';
import { getLlmSettings } from '@/lib/actions/llm-settings.actions';

async function openAiMode() {
    render(<ImportImageButton />);
    fireEvent.click(screen.getByRole('button', { name: 'Importar captura' }));
    fireEvent.click(await screen.findByRole('radio', { name: 'Con IA (tu clave)' }));
    await screen.findByText(/se enviará a OpenAI · gpt-4\.1-mini con tu clave/);
}
async function openAiModeAndUpload() {
    await openAiMode();
    const inputs = document.querySelectorAll('input[type="file"]');
    // gallery (OCR), gallery (IA), cámara (IA): la segunda es la de IA.
    await waitFor(() => expect(inputs[1]).toBeEnabled());
    fireEvent.change(inputs[1], { target: { files: [new File(['png'], 'ibkr.png', { type: 'image/png' })] } });
}

describe('importación por captura con LLM (frontend)', () => {
    beforeEach(() => { vi.clearAllMocks(); });

    it('antes de subir declara proveedor/modelo BYOK, límites, privacidad y cámara; sin keep_image', async () => {
        await openAiMode();
        expect(screen.getByText(/Si pesa más, recórtala/)).toBeInTheDocument();
        expect(screen.getByText(/se borran los metadatos EXIF antes de enviar y GerarAI no conserva la imagen/)).toBeInTheDocument();
        expect(screen.getByRole('button', { name: /Hacer una foto/ })).toBeInTheDocument();
        expect(document.querySelector('input[capture="environment"]')).not.toBeNull();
        expect(screen.queryByLabelText(/Conservar la imagen/)).toBeNull();
        expect(previewCaptureImage).not.toHaveBeenCalled();
    });

    it('sin clave BYOK no se ofrece subir: degradación declarada con cómo configurar', async () => {
        vi.mocked(getLlmSettings).mockResolvedValueOnce({
            source: 'platform', status: 'missing_key', provider: 'openai', model: null,
            api_key_configured: false, providers: [],
        } as never);
        render(<ImportImageButton />);
        fireEvent.click(screen.getByRole('button', { name: 'Importar captura' }));
        fireEvent.click(await screen.findByRole('radio', { name: 'Con IA (tu clave)' }));
        expect(await screen.findByRole('alert')).toHaveTextContent(/tu propia clave de IA y todavía no hay ninguna configurada/);
        expect(screen.getByRole('link', { name: 'Configurar mi clave de IA' })).toHaveAttribute('href', '/settings/ia');
        expect(screen.getByRole('button', { name: /Elegir captura de tu bróker/ })).toBeDisabled();
    });

    it('preview IBKR: divisa SIN_DATOS sin precargar la base, abreviado marcado, apalancamiento y residuo declarados', async () => {
        await openAiModeAndUpload();
        expect(await screen.findByText(/Bróker detectado: interactive_brokers · estimado/)).toBeInTheDocument();
        expect(screen.getByLabelText('Ticker', { selector: '#capture-0-ticker' })).toHaveValue('UBER');
        expect(screen.getByLabelText('Cantidad', { selector: '#capture-1-quantity' })).toHaveValue('279');
        // Divisa del instrumento no visible: vacía, nunca la del total/base.
        expect(screen.getByLabelText('Divisa', { selector: '#capture-0-currency' })).toHaveValue('');
        expect(screen.getAllByText(/Divisa del instrumento no visible: elígela tú/).length).toBe(2);
        expect(screen.getByText(/Leído: USD Efectivo -5\.30K · Cifra abreviada: no es un saldo exacto importable/)).toBeInTheDocument();
        expect(screen.getByText(/Apalancamiento declarado: la exposición bruta suma 248,5 %/)).toBeInTheDocument();
        expect(screen.getByText(/Residuo declarado -5,97/)).toBeInTheDocument();
        expect(screen.getByText(/Fecha de compra, comisiones y coste fiscal: sin datos/)).toBeInTheDocument();
        expect(screen.getByText(/Confianza 62 % · Confianza baja/)).toBeInTheDocument();
        const confirm = screen.getByRole('button', { name: 'Confirmar e importar' });
        expect(confirm).toBeDisabled();
        expect(confirmPortfolioImage).not.toHaveBeenCalled();
        // El usuario aporta la divisa del instrumento y acusa el residuo.
        fireEvent.change(screen.getByLabelText('Divisa', { selector: '#capture-0-currency' }), { target: { value: 'USD' } });
        fireEvent.change(screen.getByLabelText('Divisa', { selector: '#capture-1-currency' }), { target: { value: 'USD' } });
        fireEvent.click(screen.getByLabelText(/He visto los avisos y el residuo declarado/));
        fireEvent.click(screen.getByLabelText(/He revisado cada campo y confirmo/));
        await waitFor(() => expect(confirm).toBeEnabled());
        fireEvent.click(confirm);
        await waitFor(() => expect(reviewPortfolioImage).toHaveBeenCalledWith('b'.repeat(64), [
            { ticker: 'UBER', quantity: '15', currency: 'USD', confirmed: true },
            { ticker: 'ASTS', quantity: '279', currency: 'USD', confirmed: true },
        ]));
        await waitFor(() => expect(confirmPortfolioImage).toHaveBeenCalledWith(7));
    });

    it('no-cuadra bloqueante (fixture 06): cartera bloqueada sin acuse que lo salte; seguimiento sí', async () => {
        vi.mocked(previewCaptureImage).mockResolvedValueOnce({ ok: true, data: normalizeCapturePreview({
            image_hash: 'c'.repeat(64),
            extraction: {
                broker: { id: 'degiro', label_raw: 'DEGIRO' },
                base_currency: { value: 'EUR' },
                positions: [{ ticker: 'AAA', exchange: 'XAMS', currency: 'EUR', quantity: '10', price: '100.00', avg_price: '80.00', market_value: '1200.00', raw_text: 'AAA 10 100,00 1.200,00', confidence: { quantity: 0.98 } }],
                cash: [{ currency: 'EUR', amount: '100.00', exact: true, raw_text: 'Saldo 100,00' }],
                totals: { currency: 'EUR', total_value: '2000.00', positions_value: '1200.00', cash_total: '100.00', cash_total_exact: true },
            },
            checks: [{ id: 'qty-price-value', verdict: 'fail', severity: 'blocking', detail: 'AAA 10 × 100,00 = 1.000,00, pero la captura dice 1.200,00' }],
        }) });
        await openAiModeAndUpload();
        expect(await screen.findByText(/No cuadra \(bloqueante en cartera\)/)).toBeInTheDocument();
        expect(screen.getByText(/en cartera no se puede confirmar hasta corregir/)).toBeInTheDocument();
        fireEvent.click(screen.getByLabelText(/He revisado cada campo y confirmo/));
        expect(screen.getByRole('button', { name: 'Confirmar e importar' })).toBeDisabled();
        expect(confirmPortfolioImage).not.toHaveBeenCalled();
        // Salida declarada: solo seguimiento, sin cantidades.
        fireEvent.click(screen.getByLabelText(/Solo seguimiento/));
        // Cambiar de destino exige confirmar de nuevo expresamente.
        fireEvent.click(screen.getByLabelText(/He revisado cada campo y confirmo/));
        await waitFor(() => expect(screen.getByRole('button', { name: 'Confirmar e importar' })).toBeEnabled());
        fireEvent.click(screen.getByRole('button', { name: 'Confirmar e importar' }));
        await waitFor(() => expect(addToWatchlist).toHaveBeenCalledWith('AAA'));
        expect(reviewPortfolioImage).not.toHaveBeenCalled();
    });

    it('captura ilegible: estado claro y sin guardar nada', async () => {
        vi.mocked(previewCaptureImage).mockResolvedValueOnce({ ok: false, kind: 'unreadable', error: 'ilegible' });
        await openAiModeAndUpload();
        expect(await screen.findByRole('alert')).toHaveTextContent(/No se pudo leer la captura/);
        expect(confirmPortfolioImage).not.toHaveBeenCalled();
    });

    it('429 recuperable: cuenta atrás y la pantalla se conserva para reintentar', async () => {
        vi.mocked(previewCaptureImage).mockResolvedValueOnce({ ok: false, kind: 'rate_limit', error: '429', retryAfterSeconds: 30 });
        await openAiModeAndUpload();
        expect(await screen.findByRole('alert')).toHaveTextContent(/ha limitado las peticiones \(429\)/);
        expect(screen.getByRole('button', { name: /Reintentar lectura \(30 s\)/ })).toBeDisabled();
        expect(screen.getByText(/se borran los metadatos EXIF/)).toBeInTheDocument();
    });

    it('lógica del contrato: normalización, bloqueo, exposición y pendientes en es/en', () => {
        expect(IBKR_PREVIEW.brokerInferred).toBe(true);
        expect(IBKR_PREVIEW.baseCurrency).toBeNull();
        expect(IBKR_PREVIEW.cash[1]).toMatchObject({ currency: 'USD', exact: false });
        const drafts = captureDrafts(IBKR_PREVIEW);
        expect(drafts[0].currency).toBe('');
        expect(captureGrossExposurePct(drafts)).toBeCloseTo(248.52);
        expect(captureBlockingFailures(IBKR_PREVIEW.checks)).toEqual([]);
        expect(captureBlockingFailures([{ id: 'x', verdict: 'fail', severity: 'blocking', detail: '' }])).toHaveLength(1);
        expect(fieldConfidence({ quantity: 0.5 }, 'quantity')).toBe(0.5);
        expect(fieldConfidence(null, 'quantity')).toBeNull();
        expect(capturePending(drafts, 'portfolio', es)).toContain('sin divisa válida');
        expect(capturePending(drafts, 'watchlist', en)).toBeNull();
        expect(capturePending([], 'watchlist', es)).toBe('Incluye al menos una posición.');
    });
});

it.each([
    ['es', 'unreadable'], ['en', 'unreadable'], ['es', 'invalid'], ['en', 'invalid'],
] as const)('un reemplazo fallido invalida la captura revisada (%s, %s)', async (locale, failure) => {
    vi.clearAllMocks();
    const t = createTranslator(locale);
    const getConfirm = () => screen.queryByRole('button', { name: t('portfolio.importCapture.confirmCta') });
    const openPicker = () => fireEvent.click(screen.getByRole('button', { name: t('portfolio.importImage.changeImage') }));
    const newPreview = { ...IBKR_PREVIEW, imageHash: 'c'.repeat(64), positions: [{ ...IBKR_PREVIEW.positions[0], ticker: 'MSFT' }] };
    const previewAction = vi.mocked(previewCaptureImage);
    previewAction.mockResolvedValueOnce({ ok: true, data: IBKR_PREVIEW });
    if (failure === 'unreadable') previewAction.mockResolvedValueOnce({ ok: false, kind: 'unreadable', error: 'fixture' });
    previewAction.mockResolvedValueOnce({ ok: true, data: newPreview });
    render(<LocaleProvider locale={locale}><ImportImageButton /></LocaleProvider>);
    fireEvent.click(screen.getByRole('button', { name: t('portfolio.importImage.cta') }));
    fireEvent.click(await screen.findByRole('radio', { name: t('portfolio.importCapture.modeAi') }));
    const [, gallery] = document.querySelectorAll('input[type=file]');
    const upload = (name: string, type = 'image/png') => fireEvent.change(gallery, { target: { files: [new File(['bytes'], name, { type })] } });
    const check = (key: 'warningAck' | 'confirmAck') => screen.getByLabelText(t(`portfolio.importCapture.${key}`));
    const currency = (index: number) => screen.getByLabelText(t('portfolio.importCapture.currencyLabel'), { selector: `#capture-${index}-currency` });
    await waitFor(() => expect(gallery).toBeEnabled());
    upload('a.png');
    await screen.findByDisplayValue('UBER');
    for (let index = 0; index < 2; index++) fireEvent.change(currency(index), { target: { value: 'USD' } });
    fireEvent.click(check('warningAck'));
    fireEvent.click(check('confirmAck'));
    expect(getConfirm()).toBeEnabled();
    openPicker();
    expect(getConfirm()).toBeEnabled(); // Cerrar el selector sin escoger conserva A.
    upload(failure === 'invalid' ? 'b.txt' : 'b.png', failure === 'invalid' ? 'text/plain' : 'image/png');
    expect(await screen.findByRole('alert')).toHaveTextContent(t(failure === 'unreadable' ? 'portfolio.importCapture.errorUnreadable' : 'portfolio.importImage.fileType'));
    expect(getConfirm()).not.toBeInTheDocument();
    expect(screen.queryByDisplayValue('UBER')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: t('portfolio.importCapture.chooseCta') })).toBeEnabled();
    expect(reviewPortfolioImage).not.toHaveBeenCalled();
    expect(confirmPortfolioImage).not.toHaveBeenCalled();
    expect(addToWatchlist).not.toHaveBeenCalled();
    upload('c.png');
    await screen.findByDisplayValue('MSFT');
    expect(check('warningAck')).not.toBeChecked();
    expect(check('confirmAck')).not.toBeChecked();
    expect(getConfirm()).toBeDisabled();
    fireEvent.change(currency(0), { target: { value: 'USD' } });
    fireEvent.click(check('warningAck'));
    fireEvent.click(check('confirmAck'));
    fireEvent.click(getConfirm()!);
    await waitFor(() => expect(confirmPortfolioImage).toHaveBeenCalledExactlyOnceWith(7));
    expect(reviewPortfolioImage).toHaveBeenCalledExactlyOnceWith('c'.repeat(64), [expect.objectContaining({ ticker: 'MSFT' })]);
    expect(previewAction.mock.calls.map(([form]) => (form.get('image') as File).name)).toEqual(failure === 'unreadable' ? ['a.png', 'b.png', 'c.png'] : ['a.png', 'c.png']);
});
