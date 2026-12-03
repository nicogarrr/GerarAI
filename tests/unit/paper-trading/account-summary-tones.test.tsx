import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { AccountSummary } from '@/components/paper-trading/AccountSummary';
import type { DemoStateView } from '@/components/paper-trading/submit';
import { LocaleProvider } from '@/lib/i18n/client';

const account = (patch: Record<string, unknown> = {}) => ({
    cashEUR: 100_000, cashUSD: 0, realizedEUR: 0, realizedUSD: 0, version: 1,
    positions: [], violations: [], notices: [], ...patch,
}) as unknown as DemoStateView;

const view = (a: DemoStateView) => render(<LocaleProvider locale="es"><AccountSummary account={a} /></LocaleProvider>);
const statValue = (label: string) => screen.getByText(label).parentElement!.querySelector('div.mt-2')!;

describe('AccountSummary: el realizado se tiñe según su signo', () => {
    it('realizado positivo en tono good, negativo en bad, cero neutro', () => {
        view(account({ realizedEUR: 250, realizedUSD: -40 }));
        expect(statValue('Realizado EUR').className).toContain('text-good');
        expect(statValue('Realizado USD').className).toContain('text-bad');
    });

    it('realizado exactamente cero es neutro, ni good ni bad', () => {
        view(account());
        for (const label of ['Realizado EUR', 'Realizado USD']) {
            const value = statValue(label);
            expect(value.className).toContain('text-gray-100');
            expect(value.className).not.toContain('text-good');
            expect(value.className).not.toContain('text-bad');
        }
    });
});
