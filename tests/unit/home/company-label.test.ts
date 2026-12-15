import { readFileSync } from 'node:fs';
import path from 'node:path';

import { describe, expect, it } from 'vitest';

import { companyTickerLabel } from '@/lib/home/company-label';

// «Qué ha cambiado» nombraba solo tickers («NVDA · +2,3 %»): la primera
// lectura de Inicio era ilegible para quien empieza (prueba de Nico,
// 15-dic-2026: «tickers sin nombre»). Las filas ya reciben el nombre en
// el dato; esta etiqueta lo compone sin inventarlo ni duplicarlo.
describe('companyTickerLabel', () => {
    it('compone «Nombre (TICKER)» con el nombre que trae el dato', () => {
        expect(companyTickerLabel('NVIDIA', 'NVDA')).toBe('NVIDIA (NVDA)');
        expect(companyTickerLabel('Grupo Financiero Galicia', 'GGAL')).toBe('Grupo Financiero Galicia (GGAL)');
    });

    it('sin nombre o con espacios: solo el símbolo, como antes', () => {
        expect(companyTickerLabel(null, 'NVDA')).toBe('NVDA');
        expect(companyTickerLabel(undefined, 'NVDA')).toBe('NVDA');
        expect(companyTickerLabel('', 'NVDA')).toBe('NVDA');
        expect(companyTickerLabel('   ', 'NVDA')).toBe('NVDA');
    });

    it('nombre roto del master (fragmento de fichero/URL): solo el símbolo, nunca el placeholder', () => {
        // Caso real A12-vivo en Inicio: «CSL default.aspx.» como nombre.
        // La guarda compartida isBrokenCompanyName decide, no este helper.
        expect(companyTickerLabel('CSL default.aspx.', 'CSL')).toBe('CSL');
        expect(companyTickerLabel('https://example.com/acme', 'ACME')).toBe('ACME');
        expect(companyTickerLabel('www.acme.com', 'ACME')).toBe('ACME');
    });

    it('nombre no-string de una copia de caché antigua: solo el símbolo, sin lanzar', () => {
        // readCachedWatchlist valida símbolo y números, no el tipo del
        // nombre (fixture del revisor: localStorage con name numérico).
        expect(companyTickerLabel(42 as unknown, 'CSL')).toBe('CSL');
        expect(companyTickerLabel({ name: 'CSL' } as unknown, 'CSL')).toBe('CSL');
        expect(companyTickerLabel(['CSL'] as unknown, 'CSL')).toBe('CSL');
    });

    it('nombre legal con «.com» y puntuación: válido, se publica con el ticker', () => {
        expect(companyTickerLabel('Amazon.com, Inc.', 'AMZN')).toBe('Amazon.com, Inc. (AMZN)');
        expect(companyTickerLabel('AT&T Inc.', 'T')).toBe('AT&T Inc. (T)');
    });

    it('nombre placeholder igual al símbolo: no se duplica', () => {
        expect(companyTickerLabel('NVDA', 'NVDA')).toBe('NVDA');
        expect(companyTickerLabel('nvda', 'NVDA')).toBe('NVDA');
    });

    it('nombre que ya lleva el ticker entre paréntesis: se respeta sin repetir', () => {
        expect(companyTickerLabel('NVIDIA Corp (NVDA)', 'NVDA')).toBe('NVIDIA Corp (NVDA)');
    });

    it('nombres largos no se truncan ni se alteran', () => {
        const largo = 'Fomento de Construcciones y Contratas';
        expect(companyTickerLabel(largo, 'FCC')).toBe(`${largo} (FCC)`);
    });
});

describe('filas «Qué ha cambiado»: el nombre llega a la fila', () => {
    const source = readFileSync(path.join(process.cwd(), 'components/PersonalizedOverview.tsx'), 'utf8');

    it('watchlist y resultado único componen con companyTickerLabel', () => {
        // Guard de regresión: que ninguna de estas filas vuelva al símbolo desnudo.
        expect(source).toContain('companyTickerLabel(mover.nameUnavailable ? null : mover.name, mover.symbol)');
        expect(source).toContain('companyTickerLabel(events[0].company, events[0].ticker)');
    });

    it('oportunidad, alertas y cartera no cambian de composición', () => {
        // Oportunidad: su productor (home-overview) pone name=symbol, no hay
        // nombre real que mostrar. Alertas y Cartera: frentes reservados.
        expect(source).not.toContain('companyTickerLabel(op.');
        expect(source).not.toContain('companyTickerLabel(item.');
        expect(source).not.toContain('companyTickerLabel(alert');
    });
});
