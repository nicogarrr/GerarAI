import { render, fireEvent, cleanup } from '@testing-library/react';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';

vi.mock('@/lib/logo-analysis', () => ({ analyzeLogoPixels: vi.fn() }));

import { analyzeLogoPixels } from '@/lib/logo-analysis';
import { CompanyLogo } from '@/components/calendar/CompanyLogo';
import { avatarInitials } from '@/lib/ui/avatar-color';

const analyze = vi.mocked(analyzeLogoPixels);

const FMP = 'https://financialmodelingprep.com/image-stock/UBER.png';
const FMP_MC = 'https://financialmodelingprep.com/image-stock/UBER.MC.png';
const API = '/api/logo/UBER';
const DARK_BG = 'rgb(24, 24, 27)';

function fakeCtx(): CanvasRenderingContext2D {
    return {
        drawImage: vi.fn(),
        getImageData: vi.fn(() => ({ data: new Uint8ClampedArray(4) })),
    } as unknown as CanvasRenderingContext2D;
}

let ctx: CanvasRenderingContext2D | null;
let getContextSpy: ReturnType<typeof vi.spyOn>;
let toDataURLSpy: ReturnType<typeof vi.spyOn>;

beforeEach(() => {
    vi.clearAllMocks();
    ctx = fakeCtx();
    getContextSpy = vi
        .spyOn(HTMLCanvasElement.prototype, 'getContext')
        .mockImplementation(() => ctx);
    toDataURLSpy = vi
        .spyOn(HTMLCanvasElement.prototype, 'toDataURL')
        .mockReturnValue('data:image/png;base64,CROP');
});

afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
});

function renderAndLoad(opts: { naturalWidth?: number; naturalHeight?: number } = {}) {
    const { container } = render(<CompanyLogo ticker="UBER" name="Uber" />);
    const img = container.querySelector('img')!;
    Object.defineProperty(img, 'naturalWidth', { value: opts.naturalWidth ?? 400, configurable: true });
    Object.defineProperty(img, 'naturalHeight', { value: opts.naturalHeight ?? 200, configurable: true });
    fireEvent.load(img);
    // La clave `ticker#index` remonta el <img> al cambiar de fuente: re-leer.
    return { container, img: container.querySelector('img')! };
}

describe('CompanyLogo (lote 36)', () => {
    it('una imagen rota (naturalWidth 0) pasa a la siguiente fuente de la cadena', () => {
        const { img } = renderAndLoad({ naturalWidth: 0 });
        expect(img.src).toBe(FMP_MC);
        expect(analyze).not.toHaveBeenCalled();
    });

    it('onError encadena FMP -> variante .MC -> /api/logo y, agotada la cadena, cae a las iniciales', () => {
        const { container } = render(<CompanyLogo ticker="UBER" name="Uber" />);
        const current = () => container.querySelector('img');
        expect(current()!.src).toBe(FMP);
        fireEvent.error(current()!);
        expect(current()!.src).toBe(FMP_MC);
        fireEvent.error(current()!);
        expect(current()!.src.endsWith(API)).toBe(true);
        fireEvent.error(current()!);
        expect(current()).toBeNull();
        expect(container.textContent).toContain(avatarInitials('Uber'));
    });

    it('un placeholder real (analisis blank) pasa a la siguiente fuente', () => {
        analyze.mockReturnValue({ blank: true } as never);
        const { img } = renderAndLoad();
        expect(img.src).toBe(FMP_MC);
    });

    it('recorta el margen horneado a la caja de contenido y la muestra sobre blanco', () => {
        analyze.mockReturnValue({
            blank: false,
            bbox: { x: 10, y: 10, w: 100, h: 50 },
            background: null,
            onDark: false,
        } as never);
        const { container, img } = renderAndLoad();
        expect(toDataURLSpy).toHaveBeenCalledWith('image/png');
        expect(img.src).toBe('data:image/png;base64,CROP');
        expect(container.firstElementChild!.className).toContain('bg-white');
    });

    it('un glifo claro (onDark) se pinta sobre el fondo oscuro para que se lea', () => {
        analyze.mockReturnValue({
            blank: false,
            bbox: { x: 0, y: 0, w: 256, h: 128 },
            background: null,
            onDark: true,
        } as never);
        const { container, img } = renderAndLoad();
        // La caja llena el analisis: no hay recorte, se usa la fuente tal cual.
        expect(toDataURLSpy).not.toHaveBeenCalled();
        expect(img.src).toBe(FMP);
        expect((container.firstElementChild as HTMLElement).style.background).toBe(DARK_BG);
    });

    it('sin canvas (getContext null) se degrada a mostrar la imagen tal cual, sin avatares', () => {
        ctx = null;
        getContextSpy.mockImplementation(() => null);
        const { container, img } = renderAndLoad();
        expect(analyze).not.toHaveBeenCalled();
        expect(img.src).toBe(FMP);
        expect(img.className).not.toContain('opacity-0');
        expect(container.querySelector('[aria-hidden="true"]')).toBeNull();
    });

    it('un canvas contaminado (getImageData lanza) degrada igual: imagen tal cual', () => {
        (ctx as { getImageData: unknown }).getImageData = vi.fn(() => {
            throw new Error('tainted');
        });
        const { img } = renderAndLoad();
        expect(img.src).toBe(FMP);
        expect(img.className).not.toContain('opacity-0');
    });
});
