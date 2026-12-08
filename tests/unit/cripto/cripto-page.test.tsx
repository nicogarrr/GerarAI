// La página es un server component traducido con getT(): lib/i18n/server lee
// la cookie de locale vía next/headers; sin cookie el locale es «es».
vi.mock('next/headers', () => ({ cookies: async () => ({ get: () => undefined }) }));
import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import CriptoPage from '@/app/(root)/cripto/page';
import { t } from '@/lib/i18n/t';

describe('/cripto (pagina vacia, estado no_disponible)', () => {
    it('muestra titulo, intro y el aviso de no disponible en español', async () => {
        const { container } = render(await CriptoPage());
        expect(screen.getByRole('heading', { level: 1 }).textContent).toBe('Cripto');
        expect(screen.getByRole('status').textContent).toBe(t('markets.cripto.unavailableBody'));
        expect(container.textContent).toContain(t('markets.cripto.unavailableTitle'));
        expect(container.textContent).toContain(t('markets.cripto.intro'));
    });
    it('no muestra ninguna cifra ni precio inventado', async () => {
        const { container } = render(await CriptoPage());
        // Ni precios en $/€, ni porcentajes, ni capitalizaciones: la página
        // vacía no lleva ningún número de mercado.
        expect(container.textContent).not.toMatch(/[$€]\s?\d/);
        expect(container.textContent).not.toMatch(/\d\s?%/);
        expect(container.querySelector('table')).toBeNull();
        expect(screen.queryByRole('list')).toBeNull();
    });
});
