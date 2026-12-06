import { render } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

const inferProps = vi.hoisted(() => ({ calls: [] as Array<Record<string, unknown>> }));
vi.mock('@/components/research/InferInputsButton', () => ({
    default: (props: Record<string, unknown>) => {
        inferProps.calls.push(props);
        return null;
    },
}));

import ThesisMemo from '@/components/research/ThesisMemo';
import type { ResearchThesis } from '@/lib/actions/research.actions';

describe('ThesisMemo: props de InferInputsButton (client component)', () => {
    it('no pasa funciones al client component (React #441 en RSC, ficha ASTS)', () => {
        const thesis = {
            id: 1,
            version: 3,
            rating: 'insufficient_data',
            status: 'insufficient_data',
            created_at: '2026-10-20T10:00:00Z',
            stale: false,
            thesis_markdown: 'Contenido.',
            missing_inputs: ['monthly_arpu'],
        } as unknown as ResearchThesis;
        render(<ThesisMemo model={{ publishable: false }} thesis={thesis} ticker="ASTS" locale="es" />);
        expect(inferProps.calls.length).toBeGreaterThan(0);
        for (const props of inferProps.calls) {
            for (const [key, value] of Object.entries(props)) {
                expect(typeof value, `prop ${key}`).not.toBe('function');
            }
            expect(props.locale).toBe('es');
        }
    });
});
