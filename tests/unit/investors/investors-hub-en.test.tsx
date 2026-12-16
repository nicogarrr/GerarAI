import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

vi.mock('next/navigation', () => ({ usePathname: () => '/inversores/cartas', useSearchParams: () => new URLSearchParams(), useRouter: () => ({ push: vi.fn(), prefetch: vi.fn(), refresh: vi.fn() }) }));
vi.mock('@/lib/actions/investors.actions', () => ({ syncInvestorPortfoliosNow: vi.fn().mockResolvedValue({ success: false }) }));

import NavItems from '@/components/NavItems';
import { Pagination } from '@/app/(root)/inversores/_components/Pagination';
import { SyncPortfoliosButton } from '@/app/(root)/inversores/_components/SyncPortfoliosButton';
import { periodLabel, usd } from '@/app/(root)/inversores/_components/format';
import { LocaleProvider } from '@/lib/i18n/client';

const en = (ui: React.ReactNode) => render(<LocaleProvider locale="en">{ui}</LocaleProvider>);

describe('Inversores en inglés: hub, navegación, sincronizar y paginación', () => {
    it('el menú lateral sale en inglés con Inversores, Aprender y 13F', () => {
        en(<NavItems />);
        // En /inversores/cartas el enlace actual es el hijo exacto
        // («Investor letters», aria-current=page). La rama «Community» se
        // marca como rama visual —acordeón abierto—, no como enlace actual:
        // ni su enlace ni el de «Investors» (hermano de cartas) llevan
        // aria-current.
        expect(screen.getByRole('link', { name: 'Investor letters' }).getAttribute('aria-current')).toBe('page');
        expect(screen.getByRole('link', { name: 'Community' }).getAttribute('aria-current')).toBeNull();
        expect(screen.getByRole('button', { name: 'Collapse Community' })).toHaveAttribute('aria-expanded', 'true');
        expect(screen.getByRole('link', { name: 'Investors' }).getAttribute('aria-current')).toBeNull();
        expect(screen.getByRole('link', { name: 'Learn' })).toBeTruthy();
        // «13F» cuelga del hub Discover: el acordeón solo abre el hub de la
        // ruta; se despliega para comprobar la etiqueta en inglés.
        fireEvent.click(screen.getByRole('button', { name: 'Expand Discover' }));
        expect(screen.getByRole('link', { name: '13F' })).toBeTruthy();
    });

    it('la paginación sale en inglés', () => {
        en(<Pagination basePath="/inversores" page={2} total={3} />);
        expect(screen.getByRole('navigation', { name: 'Pagination' })).toBeTruthy();
        expect(screen.getByText('Page 2 of 3')).toBeTruthy();
        expect(screen.getByRole('link', { name: 'Previous' }).getAttribute('href')).toBe('/inversores');
        expect(screen.getByRole('link', { name: 'Next' }).getAttribute('href')).toBe('/inversores?pagina=3');
    });

    it('el botón de sincronizar sale en inglés, también su error', async () => {
        en(<SyncPortfoliosButton />);
        expect(await screen.findByText("Couldn't queue the sync. Try again.")).toBeTruthy();
        expect(screen.getByRole('button', { name: /Sync portfolios now/ })).toBeTruthy();
    });

    it('fecha del informe y valor 13F siguen el idioma; en español no cambian', () => {
        expect(periodLabel('2026-06-30', 'en')).toBe('Jun 30, 2026');
        expect(periodLabel('2026-06-30')).toMatch(/30 jun 2026/);
        expect(periodLabel(null, 'en')).toBe('N/A');
        expect(periodLabel(null)).toBe('N/D');
        expect(usd(null, '2026-06-30', 'en')).toBe('N/A');
    });
});
