import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { DocumentsList, type DocumentRow } from '@/components/research/DocumentsList';
import { tierRankFuente } from '@/lib/labels';

const row = (partial: Partial<DocumentRow> & Pick<DocumentRow, 'id' | 'title'>): DocumentRow => ({
    url: null,
    tier: 'Fuente sin clasificar',
    tierRank: tierRankFuente('tier_unknown'),
    type: 'Documento',
    published: 'fecha desconocida',
    publishedTs: null,
    ...partial,
});

describe('tierRankFuente', () => {
    it('ordena la fuente primaria antes que los artefactos internos o sin clasificar', () => {
        expect(tierRankFuente('tier_1_regulatory')).toBeLessThan(tierRankFuente('tier_5_data_provider'));
        expect(tierRankFuente('tier_5_data_provider')).toBeLessThan(tierRankFuente('tier_unknown'));
        expect(tierRankFuente('clave_futura_desconocida')).toBe(tierRankFuente('tier_unknown'));
    });
});

describe('DocumentsList orden', () => {
    it('muestra los filings oficiales antes que los artefactos internos aunque lleguen más nuevos', () => {
        render(
            <DocumentsList
                documents={[
                    row({ id: 1, title: 'Yahoo Finance market inputs 2026-10-29', tierRank: tierRankFuente('tier_5_data_provider'), tier: 'Proveedor de datos · T5', publishedTs: '2026-10-29' }),
                    row({ id: 2, title: '10-K 2025', tierRank: tierRankFuente('tier_1_regulatory'), tier: 'Regulatoria · T1', publishedTs: '2026-02-01' }),
                    row({ id: 3, title: 'WACC policy assumptions', publishedTs: '2026-10-28' }),
                ]}
            />,
        );
        const ordered = Array.from(document.querySelectorAll('.font-medium')).map((el) => el.textContent);
        expect(ordered[0]).toBe('10-K 2025');
        expect(ordered.indexOf('Yahoo Finance market inputs 2026-10-29')).toBeLessThan(ordered.indexOf('WACC policy assumptions'));
        expect(screen.queryAllByRole('link').length).toBe(0); // sin URL no hay enlace (la ficha queda como texto)
    });

    it('el enlace del documento tiene caja táctil de 44px (375px)', () => {
        render(<DocumentsList documents={[row({ id: 9, title: 'AAPL 10-Q (2026-06-27)', url: 'https://www.sec.gov/example' })]} />);
        const link = screen.getByRole('link', { name: 'AAPL 10-Q (2026-06-27)' });
        // Enlace independiente: inline-flex min-h-11 items-center (contrato 44px).
        expect(link.className).toContain('inline-flex');
        expect(link.className).toContain('min-h-11');
        expect(link.className).toContain('items-center');
        expect(link.getAttribute('rel')).toBe('noopener noreferrer');
        expect(link).toHaveAttribute('target', '_blank');
        expect(link).toHaveAttribute('href', 'https://www.sec.gov/example');
    });

    it('conserva el título sin href cuando una fila carece de URL absoluta HTTP(S)', () => {
        const documents = [
            row({ id: 1, title: 'Ruta relativa', url: '/filing' }),
            row({ id: 2, title: 'Dirección de contacto', url: 'mailto:research@example.test' }),
            row({ id: 3, title: 'Sin URL' }),
        ];
        render(<DocumentsList documents={documents} />);
        expect(screen.queryAllByRole('link')).toHaveLength(0);
        for (const { title } of documents) {
            expect(screen.getByText(title)).toBeVisible();
            expect(screen.getByText(title).closest('a[href]')).toBeNull();
        }
    });

    it('dentro del mismo tier ordena por fecha descendente y sin fecha al final', () => {
        render(
            <DocumentsList
                documents={[
                    row({ id: 1, title: '8-K antiguo', tierRank: tierRankFuente('tier_1_regulatory'), tier: 'Regulatoria · T1', publishedTs: '2026-01-10' }),
                    row({ id: 2, title: '8-K sin fecha', tierRank: tierRankFuente('tier_1_regulatory'), tier: 'Regulatoria · T1' }),
                    row({ id: 3, title: '8-K reciente', tierRank: tierRankFuente('tier_1_regulatory'), tier: 'Regulatoria · T1', publishedTs: '2026-10-01' }),
                ]}
            />,
        );
        const ordered = Array.from(document.querySelectorAll('.font-medium')).map((el) => el.textContent);
        expect(ordered).toEqual(['8-K reciente', '8-K antiguo', '8-K sin fecha']);
    });

    it('divulgación progresiva: resumen, 5 principales, glosa 10-Q una vez y ver todos', () => {
        const docs = Array.from({ length: 7 }, (_, i) => row({
            id: i + 1,
            title: i < 2 ? `ASTS 10-Q trimestre ${i}` : `Documento ${i}`,
            tierRank: tierRankFuente('tier_1_regulatory'),
            publishedTs: `2026-0${7 - i}-01`,
        }));
        render(<DocumentsList documents={docs} />);
        expect(screen.getByText(/7 documentos guardados/)).toBeTruthy();
        expect(document.querySelectorAll('.font-medium')).toHaveLength(5);
        expect(screen.getAllByText(/10-Q: informe trimestral/)).toHaveLength(1);
        fireEvent.click(screen.getByRole('button', { name: 'Ver todos los documentos (7)' }));
        expect(document.querySelectorAll('.font-medium')).toHaveLength(7);
        expect(screen.getByRole('button', { name: 'Mostrar solo los principales' })).toBeTruthy();
    });
});
