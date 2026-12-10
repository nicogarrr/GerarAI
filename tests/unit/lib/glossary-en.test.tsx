import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { GlossaryTerm, MoatTerm } from '@/components/GlossaryTerm';
import { TooltipProvider } from '@/components/ui/tooltip';
import { glossaryEntry, moatLabel, type GlossaryKey } from '@/lib/glossary';
import { GLOSSARY_KEYS } from '@/lib/glossary-keys.generated';
import { LocaleProvider } from '@/lib/i18n/client';
import { createTranslator } from '@/lib/i18n/translate';

const esT = createTranslator('es');
const enT = createTranslator('en');
const ALL_KEYS = Object.keys(GLOSSARY_KEYS) as GlossaryKey[];

describe('Glosario en inglés', () => {
    it('mismas claves en los dos idiomas, todas con término y definición', () => {
        for (const key of ALL_KEYS) {
            const es = glossaryEntry(key, esT);
            const en = glossaryEntry(key, enT);
            expect(en.term.length).toBeGreaterThan(2);
            expect(en.short.length).toBeGreaterThan(40);
            // El término puede ser un anglicismo idéntico (Owner earnings); la definición siempre se traduce.
            expect(en.short, `${key}.short`).not.toBe(es.short);
        }
    });

    it('etiquetas de moat según idioma (español por defecto)', () => {
        expect(moatLabel('switching_costs', esT)).toBe('costes de cambio');
        expect(moatLabel('switching_costs', enT)).toBe('switching costs');
        expect(moatLabel('brand', enT)).toBe('brand and intangibles');
        expect(moatLabel('custom_moat_type', enT)).toBe('custom moat type');
    });

    it('el término y el foso se pintan en el idioma elegido', () => {
        render(
            <LocaleProvider locale="en">
                <TooltipProvider>
                    <GlossaryTerm k="wacc" />
                    <MoatTerm type="network_effects" />
                </TooltipProvider>
            </LocaleProvider>,
        );
        expect(screen.getByText('WACC (weighted average cost of capital)')).toBeTruthy();
        expect(screen.getByText('network effects')).toBeTruthy();
    });

    it('sin idioma elegido sigue en español', () => {
        render(<TooltipProvider><GlossaryTerm k="wacc" /></TooltipProvider>);
        expect(screen.getByText('WACC (coste medio ponderado de capital)')).toBeTruthy();
    });
});
