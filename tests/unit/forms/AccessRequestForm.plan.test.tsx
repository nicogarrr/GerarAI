import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const { requestAccess } = vi.hoisted(() => ({ requestAccess: vi.fn() }));
vi.mock('@/lib/actions/access-request.actions', () => ({ requestAccess }));

import AccessRequestForm from '@/components/forms/AccessRequestForm';
import { LocaleProvider } from '@/lib/i18n/client';

function renderForm(defaultPlan: 'free' | 'inversor' | 'pro' = 'inversor') {
    render(
        <LocaleProvider locale="es">
            <AccessRequestForm showPlanSelect defaultPlan={defaultPlan} />
        </LocaleProvider>,
    );
}

async function submitWithPlan(plan: string) {
    fireEvent.change(screen.getByLabelText('Nombre'), { target: { value: 'Nico' } });
    fireEvent.change(screen.getByLabelText('Email'), { target: { value: 'nico@example.com' } });
    fireEvent.change(screen.getByLabelText('Plan de interés'), { target: { value: plan } });
    fireEvent.click(screen.getByLabelText(/Términos de uso/));
    fireEvent.submit(screen.getByRole('form', { name: 'Pedir acceso a GerarAI' }));
}

describe('AccessRequestForm: plan de interés', () => {
    beforeEach(() => {
        requestAccess.mockReset();
        requestAccess.mockResolvedValue({ ok: true, message: 'Solicitud recibida.' });
    });

    it('antepone el plan elegido a la nota que se envía', async () => {
        renderForm();
        fireEvent.change(screen.getByLabelText('Nota (opcional)'), { target: { value: 'Quiero probar la beta.' } });
        await submitWithPlan('pro');

        await waitFor(() => expect(requestAccess).toHaveBeenCalledOnce());
        expect(requestAccess.mock.calls[0][0].note).toBe(
            'Plan de interés: Pro (19,99 €/mes o 199 €/año previsto)\nQuiero probar la beta.',
        );
    });

    it('nace con el plan del CTA que se pulsó, no siempre con Núcleo', () => {
        renderForm('pro');
        expect(screen.getByLabelText('Plan de interés')).toHaveValue('pro');
    });

    it('si la nota es muy larga recorta la nota, nunca el plan', async () => {
        renderForm();
        fireEvent.change(screen.getByLabelText('Nota (opcional)'), { target: { value: 'x'.repeat(500) } });
        await submitWithPlan('inversor');

        await waitFor(() => expect(requestAccess).toHaveBeenCalledOnce());
        const note = requestAccess.mock.calls[0][0].note;
        expect(note.startsWith('Plan de interés: Núcleo (9,99 €/mes o 99 €/año previsto)')).toBe(true);
        expect(note.length).toBe(500);
    });
});
