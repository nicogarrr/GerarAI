import { describe, expect, it } from 'vitest';

import { newsBadge } from '@/lib/newsBadge';

// F149: article.related es la compañía que menciona el proveedor, NO una
// tenencia. La insignia «holding» solo sale si el ticker está entre los
// símbolos reales del usuario.

describe('newsBadge', () => {
    it('sin related: insignia general', () => {
        expect(newsBadge({})).toEqual({ kind: 'general' });
        expect(newsBadge({ related: null })).toEqual({ kind: 'general' });
        expect(newsBadge({ related: '  ' })).toEqual({ kind: 'general' });
    });

    it('ticker mencionado que el usuario tiene en cartera: holding', () => {
        expect(newsBadge({ related: 'aapl' }, ['MSFT', 'AAPL'])).toEqual({ kind: 'holding', ticker: 'AAPL' });
    });

    it('ticker mencionado fuera de la cartera: mentioned, nunca holding', () => {
        expect(newsBadge({ related: 'TSLA' }, ['MSFT', 'AAPL'])).toEqual({ kind: 'mentioned', ticker: 'TSLA' });
        expect(newsBadge({ related: 'TSLA' })).toEqual({ kind: 'mentioned', ticker: 'TSLA' });
    });

    it('compara sin distinguir mayúsculas ni espacios', () => {
        expect(newsBadge({ related: ' tsla ' }, [' tsla'])).toEqual({ kind: 'holding', ticker: 'TSLA' });
    });
});

describe('newsBadge con related como lista', () => {
    it('la relacionada en cartera no se queda el titular', () => {
        // Antes: holding IBE.MC con logo/nombre de Iberdrola en una
        // noticia de MSFT. La lista no acredita principal: la primera
        // citada va como mención y la de cartera aparte, relacionada.
        expect(newsBadge({ related: 'MSFT,IBE' }, ['IBE.MC', 'AAPL']))
            .toEqual({ kind: 'mentioned', ticker: 'MSFT', relatedHolding: 'IBE.MC' });
    });

    it('varias citadas con la de cartera primera: mención, no holding', () => {
        // El orden de la lista del proveedor no prueba que IBE sea la
        // principal; pintarla como tenencia afirmaría eso sin respaldo.
        expect(newsBadge({ related: 'IBE,MSFT' }, ['MSFT', 'IBE.MC']))
            .toEqual({ kind: 'mentioned', ticker: 'IBE', relatedHolding: 'MSFT' });
        expect(newsBadge({ related: 'IBE,MSFT' }, ['IBE.MC']))
            .toEqual({ kind: 'mentioned', ticker: 'IBE' });
    });

    it('varias relacionadas en cartera: se declara la primera relacionada', () => {
        expect(newsBadge({ related: 'MSFT,AAPL,IBE' }, ['IBE.MC', 'AAPL']))
            .toEqual({ kind: 'mentioned', ticker: 'MSFT', relatedHolding: 'AAPL' });
    });

    it('sin empresa propia en la lista, menciona la primera, nunca la lista', () => {
        expect(newsBadge({ related: 'MSFT,AAPL' }, ['TSLA']))
            .toEqual({ kind: 'mentioned', ticker: 'MSFT' });
    });

    it('lista vacía o basura: general', () => {
        expect(newsBadge({ related: ', ,' }, ['AAPL'])).toEqual({ kind: 'general' });
    });
});
