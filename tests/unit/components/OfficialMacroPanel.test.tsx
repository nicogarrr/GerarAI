import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { OfficialMacroPanel } from '@/components/markets/OfficialMacroPanel';
import { createFormatters } from '@/lib/format';
import { translateMessage } from '@/lib/i18n/translate';
import { OFFICIAL_MACRO_PROVIDERS, officialMacroRows } from '@/lib/free-sources/official-macro';

describe('OfficialMacroPanel', () => {
    it.each(['es', 'en'] as const)('keeps precision, Madrid fetch date and separate periods in %s', (locale) => {
        const en = locale === 'en';
        const providers = OFFICIAL_MACRO_PROVIDERS;
        const fetched = '2026-12-11T23:15:00Z';
        render(<OfficialMacroPanel fmt={createFormatters(locale)} t={(key, vars) => translateMessage(locale, key, vars)} sources={[
            { provider: 'ecb', ...providers.ecb, items: officialMacroRows('ecb', { indicators: [{ id: 'tipo_bce_mro', fuente: 'BCE', unidad: '%', tipo: 'cambio', periodo: '2026-11-11', estado: 'ok', valor: 2.15, consultado_en: fetched }] }, '2026-12-14') },
            { provider: 'eurostat', ...providers.eurostat, items: officialMacroRows('eurostat', { indicators: [{ id: 'paro_espana', fuente: 'Eurostat', dataset: 'une_rt_m', geo: 'ES', periodo: '2026-10', estado: 'ok', valor: 10.25, actualizado: '2026-12-03', consultado_en: fetched }] }, '2026-12-14') },
        ]} />);
        expect(screen.getByText(en ? '2.15%' : /2,15\s*%/)).toBeInTheDocument();
        expect(screen.getByText(en ? '10.25%' : /10,25\s*%/)).toBeInTheDocument();
        // Periodos en el idioma activo, nunca ISO crudo; el atributo
        // dateTime conserva el valor máquina.
        const periods: [string, RegExp][] = en
            ? [['2026-11-11', /Nov 11, 2026/], ['2026-10', /October 2026/], ['2026-12-03', /Dec 3, 2026/]]
            : [['2026-11-11', /11 nov 2026/], ['2026-10', /octubre de 2026/], ['2026-12-03', /3 dic 2026/]];
        for (const [date, label] of periods) {
            const time = screen.getByText(label, { selector: 'time' });
            expect(time).toHaveAttribute('datetime', date);
            expect(time).toHaveClass('whitespace-nowrap');
            expect(time.parentElement).not.toHaveClass('whitespace-nowrap');
        }
        const fetchDays = screen.getAllByText(en ? /Dec 12, 2026/ : /12 dic/, { selector: 'time' });
        expect(fetchDays).toHaveLength(2);
        for (const day of fetchDays) {
            expect(day).toHaveAttribute('datetime', fetched);
            expect(day.parentElement).toHaveTextContent(en ? 'Fetched:' : 'Consultado:');
            expect(day.parentElement).not.toHaveClass('whitespace-nowrap');
        }
        expect(screen.getByRole('link', { name: 'Source: ECB statistics' })).toHaveAttribute('href', providers.ecb.url);
    });
});
