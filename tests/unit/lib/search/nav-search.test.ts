// @vitest-environment node
import { describe, expect, it } from 'vitest';
import { mergeNavGroups, navExactMatch, navItemMatchesSearch, navSectionMatchesSearch, normalizeNavSearchTerm } from '@/lib/search/nav-search';

describe('normalizeNavSearchTerm', () => {
    it('minúsculas, sin tildes y recortado', () => {
        expect(normalizeNavSearchTerm('  Inversión Ágil ')).toBe('inversion agil');
    });
});

describe('navItemMatchesSearch', () => {
    it('«cartera» encuentra por el TÍTULO de la sección aunque el item se llame Resumen', () => {
        expect(navItemMatchesSearch(['Cartera', 'Resumen'], 'cartera')).toBe(true);
    });
    it('casa con etiqueta, alias de búsqueda y descripción, sin distinguir tildes', () => {
        expect(navItemMatchesSearch(['Exposición'], 'exposicion')).toBe(true);
        expect(navItemMatchesSearch(['Resumen', 'Inteligencia'], 'inteligencia')).toBe(true);
        expect(navItemMatchesSearch(['Resumen', '', 'Análisis de inversión'], 'inversion')).toBe(true);
    });
    it('plurales en -s, -es y -ces encuentran el singular, y al revés', () => {
        expect(navItemMatchesSearch(['Nota personal'], 'notas')).toBe(true);
        expect(navItemMatchesSearch(['Nota personal'], 'notas personales')).toBe(true);
        expect(navItemMatchesSearch(['Acción personal'], 'acciones')).toBe(true);
        expect(navItemMatchesSearch(['Luz'], 'luces')).toBe(true);
        expect(navItemMatchesSearch(['Luces'], 'luz')).toBe(true);
        expect(navItemMatchesSearch(['Diario de decisiones'], 'diarios')).toBe(true);
    });
    it('término vacío lo encuentra todo; término sin coincidencia no', () => {
        expect(navItemMatchesSearch(['Resumen'], '   ')).toBe(true);
        expect(navItemMatchesSearch(['Resumen'], 'dividendos')).toBe(false);
    });
});

describe('navSectionMatchesSearch', () => {
    it('una sección casa si ALGÚN item (aplanado) casa', () => {
        const haystacks = [['Cartera', 'Resumen'], ['Cartera', 'Alertas']];
        expect(navSectionMatchesSearch(haystacks, 'alertas')).toBe(true);
        expect(navSectionMatchesSearch(haystacks, 'cartera')).toBe(true);
        expect(navSectionMatchesSearch(haystacks, 'opciones')).toBe(false);
    });
});

describe('navExactMatch y mergeNavGroups (auditoría 0d1ed8cf)', () => {
    it('«tesis» casa exacto con el alias y «diario» con el alias largo', () => {
        expect(navExactMatch(['Biblioteca', 'Tesis'], 'tesis')).toBe(true);
        expect(navExactMatch(['Laboratorio', 'Diario de decisiones e historial verificable'], 'diario')).toBe(true);
        expect(navExactMatch(['Inicio', ''], 'principal')).toBe(false);
        expect(navExactMatch(['Resumen', 'Cartera'], 'cartera')).toBe(true);
        expect(navExactMatch(['Nota personal'], 'notas personales')).toBe(true);
    });
    it('fusiona los dos grupos «Principal» y deduplica por href', () => {
        const item = (href: string) => ({ item: { href } });
        const merged = mergeNavGroups([
            { sectionTitle: 'Principal', items: [item('/inicio'), item('/discover')] },
            { sectionTitle: 'Cartera', items: [item('/portfolio')] },
            { sectionTitle: 'Principal', items: [item('/comunidad'), item('/inicio')] },
        ]);
        expect(merged.map((g) => g.sectionTitle)).toEqual(['Principal', 'Cartera']);
        expect(merged[0].items.map(({ item }) => item.href)).toEqual(['/inicio', '/discover', '/comunidad']);
    });
});
