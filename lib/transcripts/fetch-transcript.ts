import { NextResponse } from 'next/server';

import { researchIdentityHeaders } from '@/lib/auth/research-identity';

const BACKEND_URL = process.env.FMP_BACKEND_URL;

export type TranscriptTurn = {
  speaker: string | null;
  role: string | null;
  text: string;
};

export type TranscriptPayload = {
  ticker: string;
  title: string;
  period: string;
  source_url: string | null;
  published_at: string | null;
  turns: TranscriptTurn[];
};

export type FetchTranscriptResult =
  | { ok: true; transcript: TranscriptPayload }
  | { ok: false; response: NextResponse };

/** Ultima transcripcion del backend (la identidad research nunca llega al
 *  navegador). Mismo contrato que fetchMemoMarkdown: validacion del ticker,
 *  503 sin backend, firma y mapeo de errores en un solo sitio. */
export async function fetchLatestTranscript(args: {
  tickerRaw: string;
  notFoundError: string;
  unavailableError: string;
  invalidTickerError: string;
  backendDownError: string;
}): Promise<FetchTranscriptResult> {
  const { tickerRaw, notFoundError, unavailableError, invalidTickerError, backendDownError } = args;
  if (!/^(?!\.+$)[A-Za-z0-9.^=-]{1,15}$/.test(tickerRaw)) {
    return { ok: false, response: NextResponse.json({ error: invalidTickerError }, { status: 400 }) };
  }
  if (!BACKEND_URL) {
    return { ok: false, response: NextResponse.json({ error: backendDownError }, { status: 503 }) };
  }
  const path = `/api/sources/transcripts/${encodeURIComponent(tickerRaw.toUpperCase())}/latest`;
  const identity = await researchIdentityHeaders({ method: 'GET', path });
  const upstream = await fetch(`${BACKEND_URL}${path}`, { headers: identity, cache: 'no-store' });
  if (!upstream.ok) {
    return {
      ok: false,
      response: NextResponse.json(
        { error: upstream.status === 404 ? notFoundError : unavailableError },
        { status: upstream.status },
      ),
    };
  }
  return { ok: true, transcript: (await upstream.json()) as TranscriptPayload };
}
