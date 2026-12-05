// @vitest-environment node
import { describe, expect, it } from 'vitest';

import { fetchLatestTranscript } from '@/lib/transcripts/fetch-transcript';
import { transcriptFooterLeft } from '@/lib/transcripts/transcript-pdf';

const COPY = {
  notFoundError: 'sin-transcripcion',
  unavailableError: 'pdf-no-disponible',
  invalidTickerError: 'ticker-invalido',
  backendDownError: 'backend-caido',
};

describe('fetchLatestTranscript: el copy de error lo inyecta la ruta', () => {
  it('un ticker invalido devuelve 400 con el mensaje inyectado', async () => {
    const out = await fetchLatestTranscript({ tickerRaw: '***', ...COPY });
    expect(out.ok).toBe(false);
    if (out.ok) return;
    expect(out.response.status).toBe(400);
    await expect(out.response.json()).resolves.toEqual({ error: 'ticker-invalido' });
  });
});

describe('transcriptFooterLeft', () => {
  const base = { ticker: 'ASTS', title: 't', period: '', published_at: '', turns: [] };
  it('con fuente oficial manda la fuente, no el aviso', () => {
    expect(transcriptFooterLeft({ ...base, source_url: 'https://ir.example.com/x' }, { footerDisclaimer: 'AVISO' }))
      .toBe('Fuente: https://ir.example.com/x');
  });
  it('sin fuente usa el aviso inyectado por la ruta', () => {
    expect(transcriptFooterLeft({ ...base, source_url: '' }, { footerDisclaimer: 'AVISO' })).toBe('AVISO');
  });
  it('sin fuente ni inyeccion cae al aviso del diccionario es', () => {
    expect(transcriptFooterLeft({ ...base, source_url: '' }))
      .toBe('GerarAI — documento informativo, no es asesoramiento financiero');
  });
});
