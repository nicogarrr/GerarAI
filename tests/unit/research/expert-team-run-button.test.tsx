import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const startExpertTeamJob = vi.hoisted(() => vi.fn());
const getLatestExpertTeamJob = vi.hoisted(() => vi.fn());
const fetchAiAvailability = vi.hoisted(() => vi.fn());

vi.mock('@/lib/actions/expert-thesis.actions', () => ({ startExpertTeamJob, getLatestExpertTeamJob }));
vi.mock('@/lib/ai/ai-availability-fetch', () => ({ fetchAiAvailability }));
vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh: vi.fn() }) }));

import ExpertTeamRunButton from '@/components/research/ExpertTeamRunButton';

describe('ExpertTeamRunButton (R34: puerta de disponibilidad)', () => {
    beforeEach(() => {
        vi.clearAllMocks();
        startExpertTeamJob.mockResolvedValue({ id: 1, status: 'queued', ticker: 'ASTS' });
    });

    it('con la cuota en pausa no encola y dice que la IA está en pausa', async () => {
        fetchAiAvailability.mockResolvedValue({
            feature: 'thesis', state: 'paused', can_start: false,
            reason: 'quota', retry_after_seconds: 3600, resets_at: null,
        });
        render(<ExpertTeamRunButton ticker="ASTS" hasRun={false} />);
        const button = await screen.findByRole('button', { name: /generar con expertos/i });
        await waitFor(() => expect(button).toBeDisabled());
        expect(screen.getByTestId('ai-availability-state')).toHaveTextContent(/ia en pausa/i);
        fireEvent.click(button);
        expect(startExpertTeamJob).not.toHaveBeenCalled();
    });

    it('pausa por cuota con renovación conocida: fail-fast, pausa con fecha y no encola', async () => {
        // Tras #9343 «degradado» (can_start=true) tiene respaldo y NO bloquea;
        // el fail-fast con fecha corresponde a la pausa sin respaldo.
        fetchAiAvailability.mockResolvedValue({
            feature: 'thesis', state: 'paused', can_start: false,
            reason: 'quota', retry_after_seconds: null, resets_at: '2999-12-25T00:00:00Z',
        });
        render(<ExpertTeamRunButton ticker="NVDA" hasRun={false} />);
        const button = await screen.findByRole('button', { name: /generar con expertos/i });
        await waitFor(() => expect(button).toBeDisabled());
        expect(screen.getByTestId('ai-availability-state')).toHaveTextContent(/ia en pausa/i);
        expect(screen.getByTestId('ai-availability-state')).toHaveTextContent(/25 dic/i);
        fireEvent.click(button);
        expect(startExpertTeamJob).not.toHaveBeenCalled();
    });

    it('con IA disponible encola tras el preflight fresco', async () => {
        fetchAiAvailability.mockResolvedValue({
            feature: 'thesis', state: 'unverified', can_start: true,
            reason: 'not_probed', retry_after_seconds: null, resets_at: null,
        });
        render(<ExpertTeamRunButton ticker="ASTS" hasRun={false} />);
        const button = await screen.findByRole('button', { name: /generar con expertos/i });
        await waitFor(() => expect(button).not.toBeDisabled());
        fireEvent.click(button);
        await waitFor(() => expect(startExpertTeamJob).toHaveBeenCalledWith('ASTS'));
        // Montaje + preflight al pulsar: la segunda lectura es la que autoriza.
        expect(fetchAiAvailability.mock.calls.length).toBeGreaterThanOrEqual(2);
    });
});
