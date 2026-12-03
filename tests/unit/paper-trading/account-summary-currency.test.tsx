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

describe('AccountSummary: cada saldo se pinta en SU divisa, nunca en otra', () => {
    it('el realizado EUR sale en euros y el realizado USD en dólares: importe y símbolo', () => {
        view(account({ realizedEUR: 250, realizedUSD: -40 }));
        expect(statValue('Realizado EUR').textContent).toBe('250,00\xa0€');
        expect(statValue('Realizado USD').textContent).toBe('-40,00\xa0US$');
    });

    it('el efectivo EUR sale en euros y el efectivo USD en dólares: importe y símbolo', () => {
        view(account({ cashEUR: 1234.5, cashUSD: 987.25 }));
        expect(statValue('Efectivo EUR').textContent).toBe('1.234,50\xa0€');
        expect(statValue('Efectivo USD').textContent).toBe('987,25\xa0US$');
    });
});
