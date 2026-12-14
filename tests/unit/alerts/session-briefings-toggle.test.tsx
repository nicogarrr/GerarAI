import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('@/lib/actions/session-briefings.actions', () => ({
    getSessionBriefingPreference: vi.fn(),
    setSessionBriefingPreference: vi.fn(),
}));
const { translate } = vi.hoisted(() => ({ translate: (key: string) => key }));
vi.mock('@/lib/i18n/client', () => ({ useT: () => translate }));

import SessionBriefingsToggle from '@/components/alerts/SessionBriefingsToggle';
import {
    getSessionBriefingPreference,
    setSessionBriefingPreference,
} from '@/lib/actions/session-briefings.actions';

const getPref = vi.mocked(getSessionBriefingPreference);
const setPref = vi.mocked(setSessionBriefingPreference);

beforeEach(() => {
    getPref.mockReset();
    setPref.mockReset();
});

describe('interruptor de briefings de sesión', () => {
    it('no pinta nada cuando el flag está apagado', async () => {
        getPref.mockResolvedValue({ available: false, enabled: false });
        const { container } = render(<SessionBriefingsToggle />);
        await waitFor(() => expect(getPref).toHaveBeenCalled());
        expect(container).toBeEmptyDOMElement();
    });

    it('guarda el opt-in cuando el flag está encendido', async () => {
        getPref.mockResolvedValue({ available: true, enabled: false });
        setPref.mockResolvedValue({ available: true, enabled: true });
        render(<SessionBriefingsToggle />);
        const box = await screen.findByRole('checkbox', { name: 'alerts.sessionBriefings.toggle' });
        expect(box).not.toBeChecked();
        fireEvent.click(box);
        await waitFor(() => expect(setPref).toHaveBeenCalledWith(true));
        await waitFor(() => expect(box).toBeChecked());
    });

    it('muestra el error de lectura y permite reintentar', async () => {
        getPref.mockRejectedValueOnce(new Error('red'));
        render(<SessionBriefingsToggle />);
        expect(await screen.findByRole('alert')).toHaveTextContent('alerts.sessionBriefings.errorLoad');
        getPref.mockResolvedValue({ available: true, enabled: false });
        fireEvent.click(screen.getByRole('button', { name: 'alerts.sessionBriefings.retry' }));
        expect(await screen.findByRole('checkbox')).toBeInTheDocument();
    });
});
