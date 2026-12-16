import { createHmac, createHash, timingSafeEqual } from 'node:crypto';

import type { Db } from 'mongodb';

/**
 * Canal interno scheduler→Next para BCT-05 (decisión de transporte (a)):
 * Python firma cada llamada con una clave DEDICADA (COMMUNITY_ALIAS_SYNC_SECRET,
 * distinta de RESEARCH_AUTH_SECRET), con timestamp + nonce de un solo uso y el
 * hash del cuerpo. Next verifica y consume el nonce en Mongo (único + TTL),
 * así un replay sobrevive a varios procesos y reinicios. La ruta re-lee la
 * autoridad Mongo; nunca confía en datos del llamante más allá de parámetros
 * de paginación. Python no recibe credenciales Mongo; Next no recibe SQL.
 */

export const COMMUNITY_ALIAS_SYNC_PATH = '/api/internal/community-alias-sync';
export const COMMUNITY_ALIAS_SYNC_SCOPE = 'community-alias-sync';
export const COMMUNITY_ALIAS_SYNC_NONCES = 'community_alias_sync_nonces';

const MAX_SKEW_MS = 300_000;
const NONCE_TTL_SECONDS = 900;
const NONCE_RE = /^[0-9a-f]{32}$/;
const SIGNATURE_RE = /^[0-9a-f]{64}$/;

export function communityAliasSyncMessage(timestamp: string, nonce: string, body: string): string {
  const bodyHash = createHash('sha256').update(body, 'utf8').digest('hex');
  return `${COMMUNITY_ALIAS_SYNC_SCOPE}:${timestamp}:${nonce}:POST:${COMMUNITY_ALIAS_SYNC_PATH}:${bodyHash}`;
}

export function signCommunityAliasSync(secret: string, timestamp: string, nonce: string, body: string): string {
  return createHmac('sha256', secret).update(communityAliasSyncMessage(timestamp, nonce, body)).digest('hex');
}

let nonceIndexPromise: Promise<unknown> | null = null;
function ensureNonceIndex(db: Db): Promise<unknown> {
  nonceIndexPromise ??= db.collection<{ _id: string; createdAt: Date }>(COMMUNITY_ALIAS_SYNC_NONCES).createIndex(
    { createdAt: 1 },
    { expireAfterSeconds: NONCE_TTL_SECONDS, name: 'community_alias_sync_nonces_ttl' },
  ).catch(() => undefined);
  return nonceIndexPromise;
}

/** true la primera vez que se ve el nonce; false si ya fue consumido (replay). */
async function consumeSyncNonce(db: Db, nonce: string, now: Date): Promise<boolean> {
  void ensureNonceIndex(db);
  try {
    await db.collection<{ _id: string; createdAt: Date }>(COMMUNITY_ALIAS_SYNC_NONCES).insertOne({ _id: nonce, createdAt: now });
    return true;
  } catch (error) {
    if ((error as { code?: number })?.code === 11000) return false;
    throw error;
  }
}

export type SyncAuthResult = 'ok' | 'bad_request' | 'stale' | 'bad_signature' | 'replay';

export async function verifyCommunityAliasSyncRequest(
  db: Db,
  secret: string,
  { timestamp, nonce, signature, body }: { timestamp: string; nonce: string; signature: string; body: string },
  now: Date = new Date(),
): Promise<SyncAuthResult> {
  if (!/^\d{1,12}$/.test(timestamp) || !NONCE_RE.test(nonce) || !SIGNATURE_RE.test(signature)) return 'bad_request';
  const skew = Math.abs(now.getTime() - Number(timestamp) * 1000);
  if (!Number.isFinite(skew) || skew > MAX_SKEW_MS) return 'stale';
  const expected = signCommunityAliasSync(secret, timestamp, nonce, body);
  const same = timingSafeEqual(Buffer.from(expected, 'hex'), Buffer.from(signature, 'hex'));
  if (!same) return 'bad_signature';
  return (await consumeSyncNonce(db, nonce, now)) ? 'ok' : 'replay';
}
