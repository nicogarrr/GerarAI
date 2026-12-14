import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

vi.mock('next/headers', () => ({ cookies: async () => ({ get: () => undefined }), headers: async () => new Headers() }));
vi.mock('@/lib/research/what-to-believe', () => ({ getWhatToBelieve: async () => null }));
vi.mock('@/lib/research/fair-value', () => ({
    getCanonicalFairValue: async () => ({
        value: 171.22,
        source: 'tesis',
        label: 'Tesis publicada v3',
        publishable: true,
        as_of: '2026-11-20',
        thesis_version: 3,
        stale: false,
        rule: 'tesis_vigente',
        reason: null,
        currency: 'USD',
        precedence: 'tesis publicada vigente > motor publicable > tesis antigua > motor orientativo',
    }),
}));
vi.mock('@/components/research/WhatToBelieveView', () => ({
    WhatToBelieveView: () => <div data-testid="what-to-believe-view" />,
}));

import { WhatToBelieveSection } from '@/components/research/WhatToBelieveSection';

describe('WhatToBelieveSection', () => {
    it('antepone la tarjeta canónica de valor justo a la sección de creencias', async () => {
        render(await WhatToBelieveSection({ ticker: 'TEST' }));

        const card = screen.getByTestId('fair-value-card');
        expect(card).toHaveTextContent('Valor justo');
        expect(card).toHaveTextContent('171,22 US$');
        expect(card).toHaveTextContent('Tesis publicada v3');
        expect(screen.getByTestId('what-to-believe-view')).toBeInTheDocument();
    });
});
