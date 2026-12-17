// @vitest-environment node
import { describe, expect, it } from 'vitest';

import { exactSymbolFirst, isShortTickerQuery, marketPriority, onePerIssuer, relevantSearchResults } from '@/lib/market/search-results';

const r = (symbol: string, description?: string) => ({ symbol, description });
const syms = (rows: { symbol: string }[]) => rows.map((x) => x.symbol);

describe('onePerIssuer', () => {
    it('oculta el ADR desnudo si existe el listado base con sufijo del mismo emisor', () => {
        const rows = [r('ASML', 'ASML Holding NV'), r('ASML.AS', 'ASML Holding N.V.')];
        expect(syms(onePerIssuer(rows))).toEqual(['ASML.AS']);
    });
    it('NO funde emisores distintos con el mismo ticker base (Almonty vs Almirall)', () => {
        const rows = [r('ALM', 'Almonty Industries'), r('ALM.MC', 'Almirall SA')];
        expect(syms(onePerIssuer(rows))).toEqual(['ALM', 'ALM.MC']);
    });
    it('un ticker exacto escrito gana al listado con sufijo del mismo emisor', () => {
        const rows = [r('KO', 'Coca-Cola Co'), r('KO.MX', 'Femsa SAB'), r('KO.VI', 'Coca Cola Co')];
        expect(syms(onePerIssuer(rows, 'ko'))).toEqual(['KO', 'KO.MX']); // KO.MX es otro emisor (primer término distinto) y se conserva; KO.VI se oculta
    });
    it('funde el mismo emisor aunque un nombre lleve acento y el otro no', () => {
        const rows = [r('TEF', 'Telefónica SA'), r('TEF.MC', 'Telefonica SA')];
        expect(syms(onePerIssuer(rows))).toEqual(['TEF.MC']);
    });
    it('ITX razón social e ITX.MC nombre comercial con la razón entre paréntesis: una fila', () => {
        const rows = [r('ITX', 'Industria de Diseño Textil SA'), r('ITX.MC', 'Inditex (Industria de Diseño Textil)')];
        expect(syms(onePerIssuer(rows, 'inditex'))).toEqual(['ITX.MC']);
    });
    it('mismo emisor en dos sufijos: queda el mercado más líquido (TEF.MC sobre TEF.DE y el desnudo)', () => {
        const rows = [r('TEF.DE', 'Telefonica SA'), r('TEF', 'Telefonica SA'), r('TEF.MC', 'Telefónica, S.A.')];
        expect(syms(onePerIssuer(rows, 'telefonica'))).toEqual(['TEF.MC']);
    });
    it('clases de acciones no se funden (BRK.A/BRK.B)', () => {
        const rows = [r('BRK.A', 'Berkshire Hathaway'), r('BRK.B', 'Berkshire Hathaway')];
        expect(syms(onePerIssuer(rows))).toEqual(['BRK.A', 'BRK.B']);
    });
    it('sin descripción no se oculta nada', () => {
        expect(syms(onePerIssuer([r('AAA'), r('AAA.L')]))).toEqual(['AAA', 'AAA.L']);
    });
});

describe('orden de resultados', () => {
    it('exactSymbolFirst sube la coincidencia exacta (por símbolo o displaySymbol) y conserva el resto', () => {
        const rows = [{ symbol: 'SAP.TO' }, { symbol: 'SAPX', displaySymbol: 'SAP' }, { symbol: 'SAP' }];
        expect(syms(exactSymbolFirst(rows, ' sap '))).toEqual(['SAPX', 'SAP', 'SAP.TO']);
        expect(exactSymbolFirst(rows, '  ')).toBe(rows);
    });
    it('marketPriority: la relevancia del nombre manda sobre el mercado («microsoft»)', () => {
        const rows = [
            r('MSFT.MX', 'Microsoft Corp'),
            r('ZZZ', 'Contiene xmicrosoftx de pasada'),
            r('MSFT', 'Microsoft Corp'),
            r('AAA.L', 'Algo Microsoft Holdings'),
        ];
        // Nombre que empieza por lo tecleado primero (mercado desempata:
        // MSFT desnudo antes que MSFT.MX); el que solo lo contiene, último.
        expect(syms(marketPriority(rows, 'microsoft'))).toEqual(['MSFT', 'MSFT.MX', 'AAA.L', 'ZZZ']);
    });
    it('marketPriority: el nombre exacto gana al prefijo de ticker («ford»)', () => {
        const rows = [r('FOR', 'Forestar Group'), r('F', 'Ford Motor Co')];
        expect(syms(marketPriority(rows, 'ford'))).toEqual(['F', 'FOR']);
        const multi = [r('SNT', 'Santander Bank NA'), r('SAN', 'Banco Santander SA')];
        // «santander banco»: solo Banco Santander casa todas las palabras.
        expect(syms(marketPriority(multi, 'santander banco'))).toEqual(['SAN', 'SNT']);
    });
    it('marketPriority: exacto, luego EE. UU., luego bolsas líquidas, luego el resto, estable', () => {
        const rows = [r('CPT.BK'), r('CPT.MC'), r('CPT'), r('CPT.XX'), r('CPT.L')];
        expect(syms(marketPriority(rows, 'cpt.l'))).toEqual(['CPT.L', 'CPT', 'CPT.MC', 'CPT.BK', 'CPT.XX']);
        // sin exacto: US primero y el orden del proveedor se mantiene dentro de cada grupo
        expect(syms(marketPriority([r('A.BK'), r('A.ZZ'), r('A.MC'), r('A')], ''))).toEqual(['A', 'A.MC', 'A.BK', 'A.ZZ']);
    });
});

describe('relevantSearchResults (A11 vivo)', () => {
    it('ticker corto: descarta el difuso que no contiene lo tecleado (BBGI para «AAPL»)', () => {
        const rows = [r('BBGI', 'Beasley Broadcast Group Inc'), r('BBG', 'Bill Barrett Corp'), r('AAPL', 'Apple Inc')];
        expect(syms(relevantSearchResults(rows, 'AAPL'))).toEqual(['AAPL']);
    });
    it('conserva el símbolo acreditado por displaySymbol aunque el proveedor use otro separador', () => {
        const row = { ...r('BRK-B', 'Berkshire Hathaway'), displaySymbol: 'BRK.B' };
        expect(relevantSearchResults([r('BBGI', 'Beasley'), row], 'BRK.B')).toEqual([row]);
        expect(relevantSearchResults([r('BBGI', 'Beasley'), row], 'BRK.B FA')).toEqual([row]);
    });
    it('ticker corto: «DCA» no deja pasar NVDA, que no contiene «DCA»', () => {
        const rows = [r('NVDA', 'NVIDIA Corp'), r('DCA', 'DCA Corp')];
        expect(syms(relevantSearchResults(rows, 'DCA'))).toEqual(['DCA']);
    });
    it('texto libre: «google» conserva el difuso del proveedor (GOOGL)', () => {
        const rows = [r('GOOGL', 'Alphabet Inc')];
        expect(syms(relevantSearchResults(rows, 'google'))).toEqual(['GOOGL']);
    });
    it('comando de ficha: «MSFT T» filtra por la parte del ticker', () => {
        const rows = [r('MSFT', 'Microsoft Corp'), r('TSLA', 'Tesla Inc')];
        expect(syms(relevantSearchResults(rows, 'MSFT T'))).toEqual(['MSFT']);
    });
    it('el nombre que contiene la consulta sobrevive aunque el símbolo no (apple → Apple Inc)', () => {
        const rows = [r('AAPL', 'Apple Inc')];
        expect(syms(relevantSearchResults(rows, 'apple'))).toEqual(['AAPL']);
    });
    it('isShortTickerQuery: 2–5 caracteres con forma de símbolo; texto libre no', () => {
        expect(isShortTickerQuery('AAPL')).toBe(true);
        expect(isShortTickerQuery('BRK.B')).toBe(true);
        expect(isShortTickerQuery('google')).toBe(false);
        expect(isShortTickerQuery('banco santander')).toBe(false);
        expect(isShortTickerQuery('A')).toBe(false);
    });
});
