// @vitest-environment node
import { describe, expect, it } from 'vitest';

import { buildTranscriptPdf } from '@/lib/transcripts/transcript-pdf';

/** Páginas reales: objetos `/Type /Page` (no `/Pages`) del PDF generado. */
const pageCount = (pdf: Buffer) => (pdf.toString('latin1').match(/\/Type \/Page(?!s)\b/g) ?? []).length;

const TRANSCRIPT = {
  ticker: 'ASTS',
  title: 'ASTS Q3 2026 earnings call',
  period: '2026-Q3',
  source_url: 'https://ir.example.com/q3-2026-transcript',
  published_at: '2026-11-19T14:00:00+00:00',
  turns: [
    { speaker: 'Operator', role: 'Operator', text: 'Good afternoon, everyone.' },
    { speaker: 'Abel Avellan', role: 'Chairman and CEO', text: 'Thank you. Revenue grew.' },
  ],
};

describe('buildTranscriptPdf', () => {
    it('genera un PDF válido de una página para una transcripción corta', async () => {
        const pdf = await buildTranscriptPdf(TRANSCRIPT);
        expect(pdf.subarray(0, 5).toString('latin1')).toBe('%PDF-');
        expect(pdf.toString('latin1')).toContain('%%EOF');
        expect(pageCount(pdf)).toBe(1);
    });

    it('escribe el título del documento en el Info dict', async () => {
        const pdf = await buildTranscriptPdf(TRANSCRIPT);
        expect(pdf.toString('latin1')).toContain('/Title');
    });

    it('crece a varias páginas con turnos largos', async () => {
        const longTurn = { speaker: 'Operator', role: 'Operator', text: 'Line.\n'.repeat(400) };
        const pdf = await buildTranscriptPdf({ ...TRANSCRIPT, turns: [longTurn] });
        expect(pageCount(pdf)).toBeGreaterThan(1);
    });

    it('acepta turnos sin hablante (transcripción sin marcas)', async () => {
        const pdf = await buildTranscriptPdf({
            ...TRANSCRIPT,
            turns: [{ speaker: null, role: null, text: 'Texto corrido sin hablantes.' }],
        });
        expect(pdf.subarray(0, 5).toString('latin1')).toBe('%PDF-');
    });
});
