// @vitest-environment node
import { inflateSync } from 'node:zlib';

import { describe, expect, it } from 'vitest';

import { buildTranscriptPdf, winAnsiSafe } from '@/lib/transcripts/transcript-pdf';

/** Streams FlateDecode del PDF ya inflados: el texto real que vera el lector. */
function inflatedStreams(pdf: Buffer): string {
    const raw = pdf.toString('latin1');
    const parts: string[] = [];
    const re = /stream\r?\n([\s\S]*?)endstream/g;
    for (const match of raw.matchAll(re)) {
        try {
            parts.push(inflateSync(Buffer.from(match[1], 'latin1')).toString('latin1'));
        } catch {
            // Stream no flate (imagen, metadatos): no aplica a esta inspeccion.
        }
    }
    return parts.join('\n');
}

/**
 * Texto legible del PDF: pdfkit escribe las cadenas como <hex> en el content
 * stream; se decodifican a latin1 (WinAnsi) para inspeccionar lo dibujado con
 * las fuentes estandar (Helvetica). Las tipografias TTF embebidas usan ids de
 * glifo y no se inspeccionan aqui.
 */
function pdfText(pdf: Buffer): string {
    const content = inflatedStreams(pdf);
    const chunks: string[] = [];
    for (const match of content.matchAll(/<([0-9a-fA-F]+)>/g)) {
        chunks.push(Buffer.from(match[1], 'hex').toString('latin1'));
    }
    return chunks.join('\n');
}

const TRANSCRIPT = {
    ticker: 'ASTS',
    title: 'ASTS Q3 2026 earnings call',
    period: '2026-Q3',
    source_url: 'https://ir.example.com/q3-2026-transcript',
    published_at: '2026-11-19T14:00:00+00:00',
    turns: [{ speaker: 'Operator', role: 'Operator', text: 'Good afternoon, everyone.' }],
};

describe('winAnsiSafe', () => {
    it('sustituye simbolos fuera de WinAnsi por equivalentes legibles', () => {
        expect(winAnsiSafe('Crecimiento ≥ 20% y guia → al alza')).toBe('Crecimiento >= 20% y guia -> al alza');
        // ±, —, … y las comillas tipograficas SI son CP1252: se conservan.
        expect(winAnsiSafe('±2% — bien… “ok”')).toBe('±2% — bien… “ok”');
    });

    it('deja caer a "?" lo no representable sin equivalente', () => {
        expect(winAnsiSafe('tick \u0007ick')).toBe('tick ?ick');
    });
});

describe('buildTranscriptPdf unicode', () => {
    it('el texto del PDF lleva los equivalentes, no caracteres corruptos', async () => {
        const pdf = await buildTranscriptPdf({
            ...TRANSCRIPT,
            turns: [
                { speaker: 'Operator', role: 'Operator', text: 'Crecimiento ≥ 20% y guia → al alza.' },
            ],
        });
        const text = pdfText(pdf);
        expect(text).toContain('Crecimiento >= 20% y guia -> al alza.');
        expect(text).not.toContain('≥');
        expect(text).not.toContain('→');
    });

    it('la linea de contexto (Helvetica) lleva el periodo ya filtrado', async () => {
        const pdf = await buildTranscriptPdf({
            ...TRANSCRIPT,
            period: 'Q3 ≥ 2027',
        });
        const text = pdfText(pdf);
        expect(text).toContain('ASTS · Q3 >= 2027');
    });
});
