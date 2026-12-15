import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { NewsSummary } from '@/components/research/NewsSummary';
import { LocaleProvider } from '@/lib/i18n/client';
import type { ResearchNewsEvent } from '@/lib/actions/research.actions';

const event = {
    id: 7, ticker: 'ASTS', date: '2026-12-10', title: 'Earnings beat expectations',
    source: 'SEC', url: null, event_type: 'earnings', materiality_score: 50,
    impact_direction: 'positive', requires_update: false,
    summary: 'The company beat revenue expectations by 12 percent.',
    summary_translation: { text: 'La empresa superó las expectativas de ingresos.', target_language: 'es', machine_translation: true },
} as unknown as ResearchNewsEvent;

describe('RM-05: la traducción en caché solo se usa en su idioma', () => {
    it('con English elegido no se pinta la traducción ES cacheada', () => {
        render(<LocaleProvider locale="en"><NewsSummary event={event} /></LocaleProvider>);
        expect(screen.getByText(/beat revenue expectations/)).toBeInTheDocument();
        expect(screen.queryByText(/superó las expectativas/)).toBeNull();
    });

    it('con español elegido sí se pinta la traducción ES cacheada', () => {
        render(<LocaleProvider locale="es"><NewsSummary event={event} /></LocaleProvider>);
        expect(screen.getByText(/superó las expectativas/)).toBeInTheDocument();
    });
});
