import { describe, expect, it } from 'vitest';
import { ipoMonthsLabel } from '@/lib/calendar/ipo-months';

// Meses del backend IPO: el backend los nombra en castellano
// (ipo_calendar.py) y en inglés la página los traduce por índice con Intl.
describe('ipoMonthsLabel', () => {
    it('localiza los meses ISO y conserva el cambio de año', () => {
        expect(ipoMonthsLabel(['2026-12', '2027-01'], 'es')).toBe('diciembre de 2026, enero de 2027');
        expect(ipoMonthsLabel(['2026-12', '2027-01'], 'en')).toBe('December 2026, January 2027');
    });

    it('conserva valores desconocidos sin confundir meses inválidos con fechas', () => {
        expect(ipoMonthsLabel(['2026-00', '2026-13', '2026-1', '0000-01'], 'en')).toBe('2026-00, 2026-13, 2026-1, 0000-01');
        expect(ipoMonthsLabel(['diciembre', '2027-01'], 'en')).toBe('December, January 2027');
    });

    it('en español pasa los meses tal como los manda el backend', () => {
        expect(ipoMonthsLabel(['noviembre', 'diciembre'], 'es')).toBe('noviembre, diciembre');
    });

    it('en inglés traduce los meses castellanos', () => {
        expect(ipoMonthsLabel(['noviembre', 'diciembre'], 'en')).toBe('November, December');
        expect(ipoMonthsLabel(['enero'], 'en')).toBe('January');
        expect(ipoMonthsLabel(['agosto'], 'en')).toBe('August');
    });

    it('un mes que no se reconoce pasa tal cual, en cualquier idioma', () => {
        expect(ipoMonthsLabel(['brumaire'], 'en')).toBe('brumaire');
        expect(ipoMonthsLabel(['brumaire'], 'es')).toBe('brumaire');
    });

    it('lista vacía queda vacía', () => {
        expect(ipoMonthsLabel([], 'en')).toBe('');
    });
});
