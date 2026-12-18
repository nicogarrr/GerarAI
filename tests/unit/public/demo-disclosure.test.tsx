import { fireEvent, render, screen, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import DemoPage from '@/app/(public)/demo/page';

const LIMITATIONS = /What this demo does not show, and why/;

describe('aviso de límites de la demo pública', () => {
    it('muestra las exclusiones al abrir el aviso real, sin simular una cotización', async () => {
        render(<DemoPage />);
        const trigger = screen.getByRole('button', { name: LIMITATIONS });
        expect(trigger).toHaveAttribute('aria-expanded', 'false');
        expect(screen.queryByRole('dialog', { name: LIMITATIONS })).toBeNull();
        expect(screen.getByText(/A fixed snapshot, not today.s quote/)).toBeVisible();

        fireEvent.click(trigger);

        const panel = within(await screen.findByRole('dialog', { name: LIMITATIONS }));
        expect(trigger).toHaveAttribute('aria-expanded', 'true');
        expect(panel.getByText('Live quote · Not included')).toBeVisible();
        expect(panel.getByText(/no real-time or delayed market price/i)).toBeVisible();
        expect(panel.getByText('DCF valuation · Not included')).toBeVisible();
        expect(panel.getByText('Investment thesis · Not included')).toBeVisible();
    });
});
