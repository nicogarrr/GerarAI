import { describe, expect, it } from 'vitest';

import { isFinanciallyRelevant } from '@/lib/newsRelevance';

// Titulares sin compañía («Mercado general») solo se muestran si hablan de
// mercados, economía o empresas: lista determinista, sin modelo.

describe('isFinanciallyRelevant', () => {
    it('con compañía asociada siempre es relevante', () => {
        expect(isFinanciallyRelevant({ headline: 'Cualquier titular', related: 'TSLA' })).toBe(true);
        expect(isFinanciallyRelevant({ headline: 'Cualquier titular', related: ' tsla ' })).toBe(true);
    });

    it('término financiero en el titular: relevante', () => {
        expect(isFinanciallyRelevant({ headline: 'Fed raises interest rates amid inflation' })).toBe(true);
        expect(isFinanciallyRelevant({ headline: 'El IBEX sube por los resultados bancarios' })).toBe(true);
    });

    it('término financiero solo en el resumen: relevante', () => {
        expect(isFinanciallyRelevant({ headline: 'Un anuncio importante', summary: 'The company declared a dividend.' })).toBe(
            true,
        );
    });

    it('consejos de vida que mencionan dinero no son noticia de mercado', () => {
        expect(isFinanciallyRelevant({ headline: 'Parenting coach shares tips to raise kids on a budget' })).toBe(false);
        expect(isFinanciallyRelevant({ headline: 'Cómo ahorrar en la crianza de los peques' })).toBe(false);
    });

    it('consejos de vida que sí hablan de mercados pasan el filtro', () => {
        expect(isFinanciallyRelevant({ headline: 'Parenting coach explains inflation to families' })).toBe(true);
    });

    it('consejos de carrera sin señal de mercado se descartan aunque citen a un CEO', () => {
        expect(isFinanciallyRelevant({
            headline: "Don't make yourself indispensable at work, says expert",
            summary: 'Career advice from a CEO',
        })).toBe(false);
        expect(isFinanciallyRelevant({
            headline: 'Tech layoffs hit the job market as the economy cools',
            summary: '',
        })).toBe(true);
    });

    it('titular sin relación con mercados: no relevante', () => {
        expect(isFinanciallyRelevant({ headline: 'Helicopter tours over the canyon reopen' })).toBe(false);
        expect(isFinanciallyRelevant({ headline: 'Local team wins the championship final' })).toBe(false);
    });
});

describe('lifestyle con una señal fuerte de mercado', () => {
    it('conserva career advice cuando la señal está en el titular', () => {
        expect(isFinanciallyRelevant({ headline: 'Career advice for graduates as Fed raises interest rates' })).toBe(true);
    });

    it('conserva career advice cuando la señal solo está en el resumen', () => {
        expect(isFinanciallyRelevant({ headline: 'Career advice for graduates', summary: 'The Fed raises interest rates.' })).toBe(true);
    });

    it('conserva el ejemplo de inflación del comentario', () => {
        expect(isFinanciallyRelevant({ headline: 'Parenting coach explains inflation' })).toBe(true);
    });

    it('tolera artículos vacíos y una asociación en blanco sin inventar relevancia', () => {
        expect(isFinanciallyRelevant({})).toBe(false);
        expect(isFinanciallyRelevant({ related: ' ' })).toBe(false);
    });
});
