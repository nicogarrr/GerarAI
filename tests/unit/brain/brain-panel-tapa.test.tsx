import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

// Frente «Cerebro tapa» (14-dic-2026): el panel no debe tapar acciones ni
// quedar sin salida en móvil, y una pausa de cuota ya conocida no se
// enmascara como «comprobando» mientras se revalida.
const avail = vi.hoisted(() => ({
    current: {
        canStart: false,
        checking: true,
        failed: false,
        status: {
            feature: 'chat', state: 'paused', can_start: false, reason: 'quota',
            retry_after_seconds: 3600, resets_at: null,
        },
        refresh: async () => false,
        refreshStatus: async () => ({ kind: 'known', status: null }),
        recordQuotaPause: () => undefined,
    },
}));
vi.mock('@/components/ai/AiAvailabilityNotice', () => ({
    useAiAvailability: () => avail.current,
    AiAvailabilityNotice: () => <div data-testid="ai-notice">pausa</div>,
    aiWaitCopy: () => '',
}));
vi.mock('next/navigation', () => ({ useSearchParams: () => new URLSearchParams(), usePathname: () => '/portfolio' }));
vi.mock('@/lib/actions/knowledge-chat.actions', () => ({ askKnowledgeResult: vi.fn() }));
vi.mock('@/lib/actions/brain.actions', () => ({ chatWithPortfolio: vi.fn() }));
vi.mock('@/lib/research/assistant-actions', () => ({ askResearchAssistantAction: vi.fn() }));

import { GlobalBrainPanel } from '@/components/brain/GlobalBrainPanel';

const src = (path: string) => readFileSync(join(__dirname, '..', '..', '..', path), 'utf8');

function renderPanel(onClose = vi.fn()) {
    render(
        <GlobalBrainPanel
            userId="u1"
            knowledge={null}
            openDetail={null}
            messages={[{ role: 'assistant', content: 'Hola' }]}
            setMessages={vi.fn()}
            onClose={onClose}
            onClearKnowledge={vi.fn()}
        />,
    );
    return onClose;
}

beforeEach(() => {
    Element.prototype.scrollTo = vi.fn() as unknown as typeof Element.prototype.scrollTo;
});

describe('GlobalBrainPanel: no tapa sin salida', () => {
    it('tocar fuera (backdrop) cierra; tocar dentro no', () => {
        const onClose = renderPanel();
        const dialog = screen.getByRole('dialog');
        fireEvent.click(screen.getByLabelText('Pregunta al cerebro'));
        expect(onClose).not.toHaveBeenCalled();
        fireEvent.click(dialog);
        expect(onClose).toHaveBeenCalledTimes(1);
    });

    it('móvil: safe-area lateral, BottomNav libre y ancho acotado en escritorio', () => {
        renderPanel();
        const dialog = screen.getByRole('dialog');
        expect(dialog.className).toContain('left-[calc(0.5rem+env(safe-area-inset-left))]');
        expect(dialog.className).toContain('right-[calc(0.5rem+env(safe-area-inset-right))]');
        expect(dialog.className).toContain('bottom-[calc(5rem+env(safe-area-inset-bottom))]');
        expect(dialog.className).toContain('md:w-[min(480px,calc(100vw-2rem))]');
        expect(dialog.className).toContain('lg:w-[min(560px,calc(100vw-2rem))]');
        expect(dialog.className).not.toContain('md:w-[560px]');
        expect(dialog.className).not.toContain('lg:w-[640px]');
    });

    it('en pausa conocida revalidando, el motivo es la cuota, no «comprobando»', () => {
        renderPanel();
        const send = screen.getByRole('button', { name: /^Enviar pregunta/ });
        expect(send).toBeDisabled();
        expect(send.getAttribute('aria-label')).toMatch(/Cuota del proveedor de IA agotada/);
        expect(send.getAttribute('aria-label')).not.toMatch(/Comprobando/);
    });

    it('el marcador de carga del panel es cerrable y respeta el safe-area', () => {
        const shell = src('components/brain/GlobalBrain.tsx');
        expect(shell).toContain('data-testid="brain-panel-loading"');
        expect(shell).toContain("aria-label={t('brain.panel.closeAria')}");
        expect(shell).toContain('gerarai:end-brain-preview');
        expect(shell).toContain('left-[calc(0.5rem+env(safe-area-inset-left))]');
        // Ya no hay flotante que tape contenido ni diálogos: el acceso al
        // Cerebro vive en la cabecera (HeaderBrainButton).
        expect(shell).not.toContain('brain-fab');
        expect(shell).not.toContain('hidden items-center');
    });
});
