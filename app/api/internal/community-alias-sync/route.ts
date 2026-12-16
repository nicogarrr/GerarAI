import { NextResponse } from 'next/server';

import { connectToDatabase } from '@/database/mongoose';
import {
  acknowledgeCommunityAliasEvents,
  collectCommunityAliasBatch,
  readVerifiedCommunityAliases,
} from '@/lib/auth/community-alias-reconciler';
import { verifyCommunityAliasSyncRequest } from '@/lib/auth/community-alias-sync-auth';

export const runtime = 'nodejs';
export const dynamic = 'force-dynamic';

const JSON_HEADERS = { 'Cache-Control': 'private, no-store' };

function reply(body: Record<string, unknown>, status = 200) {
  return NextResponse.json(body, { status, headers: JSON_HEADERS });
}

/**
 * Canal interno BCT-05 (transporte (a): rutas firmadas sobre el scheduler
 * existente). Alcance limitado a la proyección de alias de comunidad; cada
 * acción RE-LEE la autoridad Mongo y la firma lleva nonce de un solo uso.
 * Apagado fail-closed: sin COMMUNITY_ALIAS_SYNC_SECRET (>=32) responde 503.
 */
export async function POST(request: Request) {
  const secret = process.env.COMMUNITY_ALIAS_SYNC_SECRET;
  if (!secret || secret.length < 32) return reply({ error: 'sync_unavailable' }, 503);
  const body = await request.text();
  if (body.length > 64_000) return reply({ error: 'bad_request' }, 400);
  const mongoose = await connectToDatabase().catch(() => null);
  const db = mongoose?.connection?.db;
  const client = mongoose?.connection?.getClient?.();
  if (!db || !client) return reply({ error: 'sync_unavailable' }, 503);
  const verdict = await verifyCommunityAliasSyncRequest(db, secret, {
    timestamp: request.headers.get('x-gerarai-sync-timestamp') ?? '',
    nonce: request.headers.get('x-gerarai-sync-nonce') ?? '',
    signature: request.headers.get('x-gerarai-sync-signature') ?? '',
    body,
  });
  if (verdict !== 'ok') return reply({ error: verdict }, verdict === 'bad_request' ? 400 : 401);
  let payload: { action?: unknown; limit?: unknown; eventIds?: unknown; aliases?: unknown };
  try {
    payload = JSON.parse(body) as typeof payload;
  } catch {
    return reply({ error: 'bad_request' }, 400);
  }
  if (payload.action === 'pull') {
    const limit = typeof payload.limit === 'number' ? payload.limit : 20;
    const { deliveries, counts, oldestPendingMs } = await collectCommunityAliasBatch(client, db, limit);
    return reply({ deliveries, counts, oldestPendingMs });
  }
  if (payload.action === 'ack') {
    const ids = Array.isArray(payload.eventIds) ? payload.eventIds.filter((id): id is string => typeof id === 'string') : [];
    return reply({ completed: await acknowledgeCommunityAliasEvents(db, ids) });
  }
  if (payload.action === 'verify') {
    const aliases = Array.isArray(payload.aliases) ? payload.aliases.filter((a): a is string => typeof a === 'string') : [];
    if (!aliases.length || aliases.length > 100) return reply({ error: 'bad_request' }, 400);
    try {
      return reply({ bindings: await readVerifiedCommunityAliases(client, db, aliases) });
    } catch {
      return reply({ error: 'bad_request' }, 400);
    }
  }
  return reply({ error: 'bad_request' }, 400);
}
