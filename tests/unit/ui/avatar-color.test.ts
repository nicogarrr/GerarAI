import { describe, expect, it } from 'vitest';

import { AVATAR_TONES, avatarInitials, avatarTone } from '@/lib/ui/avatar-color';

describe('avatarTone', () => {
    it('es estable: mismo nombre, mismo tono en cualquier recarga', () => {
        expect(avatarTone('Nico Iglesias')).toBe(avatarTone('Nico Iglesias'));
        expect(AVATAR_TONES).toContain(avatarTone('Nico Iglesias'));
    });

    it('normaliza: espacios y mayúsculas no cambian el tono', () => {
        // Muchos pares: la paleta es pequeña y un solo par puede colisionar
        // por módulo aunque la normalización esté rota.
        const names = ['Nico Iglesias', 'Ana García', 'Berto Luz', 'Carla Prada', 'David Sanz', 'Elena Ríos',
            'Fernando Gil', 'Gloria Vega', 'Hugo Mar', 'Irene Sol', 'Jorge Paz', 'Kira León',
            'Luis Tena', 'Marta Vila', 'Nora Cruz', 'Óscar Bel', 'Paula Rioja', 'Quique Mun',
            'Raúl Serra', 'Sara Polo', 'Tomás Vera', 'Úrsula Fen', 'Víctor Lia', 'Ximena Duque'];
        for (const name of names) {
            expect(avatarTone(`  ${name.toLowerCase()} `)).toBe(avatarTone(name));
            expect(avatarTone(name.toUpperCase())).toBe(avatarTone(name));
        }
    });

    it('normaliza también tabuladores y saltos de línea, no solo espacios ASCII', () => {
        // El espacio (32) aliasa por módulo en djb2 mod 8, pero \t (9) y \n (10) no:
        // sin trim, el tono cambiaría.
        expect(avatarTone('Ana\t')).toBe(avatarTone('Ana'));
        expect(avatarTone('\nAna')).toBe(avatarTone('Ana'));
        expect(avatarTone('\tAna García\n')).toBe(avatarTone('Ana García'));
    });

    it('nunca devuelve un tono fuera de la paleta (índice siempre en rango)', () => {
        for (const name of ['a', 'ℤ', '日本語 名前', 'x'.repeat(200), '🚀', 'María José de la Fuente']) {
            expect(AVATAR_TONES).toContain(avatarTone(name));
        }
    });

    it('los 8 tonos son alcanzables (mata mutantes del módulo, p. ej. % 7)', () => {
        const tones = new Set<string>();
        for (let i = 0; i < 100; i += 1) tones.add(avatarTone(`user${i}`));
        expect(tones.size).toBe(AVATAR_TONES.length);
    });

    it('normaliza unicode: «\u1E9E» (ẞ mayúscula) da el mismo tono que «\u00DF» (ß)', () => {
        expect('\u1E9E'.toLowerCase()).toBe('\u00DF'); // premisa del caso
        expect(avatarTone('\u1E9E')).toBe(avatarTone('\u00DF'));
    });

    it('nombres distintos reparten por la paleta (no todo al mismo tono)', () => {
        const tones = new Set(['Ana', 'Berto', 'Carla', 'David', 'Elena', 'Fernando', 'Gloria', 'Hugo'].map(avatarTone));
        expect(tones.size).toBeGreaterThan(1);
    });
});

describe('avatarInitials', () => {
    it('dos palabras: primera letra de la primera y de la última, en mayúsculas', () => {
        expect(avatarInitials('Nico Iglesias')).toBe('NI');
        expect(avatarInitials('María José de la Fuente')).toBe('MF');
    });

    it('una palabra: una sola inicial', () => {
        expect(avatarInitials('nico')).toBe('N');
    });

    it('la inicial es la primera letra o cifra, no un paréntesis ni un símbolo', () => {
        expect(avatarInitials('(Oakmark)')).toBe('O');
        expect(avatarInitials('42Wall')).toBe('4');
    });

    it('acentos se conservan en mayúscula y unicode no rompe', () => {
        expect(avatarInitials('álvaro núñez')).toBe('ÁN');
        expect(avatarInitials('日本語 名前')).toBe('日名');
    });

    it('palabras sin letras ni cifras no cuentan como palabra', () => {
        // Sin el filtro, la primera palabra «---» daría la inicial «?».
        expect(avatarInitials('--- Ana')).toBe('A');
        expect(avatarInitials('Ana ---')).toBe('A');
        expect(avatarInitials('--- Ana ---')).toBe('A');
    });

    it('sin nombre usable: "?"', () => {
        expect(avatarInitials('   ')).toBe('?');
        expect(avatarInitials('---')).toBe('?');
        expect(avatarInitials('🚀🚀')).toBe('?');
    });
});
