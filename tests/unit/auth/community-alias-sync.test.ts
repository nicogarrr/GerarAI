// @vitest-environment node
import { MongoClient, ObjectId } from 'mongodb';
import { MongoMemoryReplSet } from 'mongodb-memory-server';
import { afterAll, beforeAll, describe, expect, it } from 'vitest';

import {
  changeCommunityAlias,
  COMMUNITY_ALIAS_COLLECTIONS,
} from '@/lib/auth/community-alias-authority';
import {
  acknowledgeCommunityAliasEvents,
  collectCommunityAliasBatch,
  ensureCommunityAliasOutboxIndex,
} from '@/lib/auth/community-alias-reconciler';
import {
  COMMUNITY_ALIAS_SYNC_NONCES,
  signCommunityAliasSync,
  verifyCommunityAliasSyncRequest,
} from '@/lib/auth/community-alias-sync-auth';

const SECRET = 'test-sync-secret-0123456789abcdef0123456789';

it('firma del canal: vector cruzado con data-engine/app/services/community_alias_sync.py', () => {
  expect(signCommunityAliasSync(SECRET, '1765834800', 'aa11bb22cc33dd44ee55ff6600112233', '{"action":"pull","limit":20}'))
    .toBe('8925b0934fdfd96ee4fe2145a06005a36b3c9634cc3238e010ca513527d141a8');
});

describe.runIf(process.env.RUN_COMMUNITY_ALIAS_MONGO_TESTS === '1')('canal firmado scheduler→Next (BCT-05)', () => {
  let server: MongoMemoryReplSet | undefined;
  let client: MongoClient | undefined;
  const connection = (): MongoClient => client!;

  beforeAll(async () => {
    server = await MongoMemoryReplSet.create({ replSet: { count: 1 } });
    client = await MongoClient.connect(server.getUri());
  }, 60_000);

  afterAll(async () => {
    await client?.close();
    await server?.stop();
  });

  it('verifica timestamp/firma y consume el nonce una sola vez', async () => {
    const db = connection().db('alias_sync_auth');
    const now = new Date('2026-12-16T02:00:00Z');
    const ts = String(Math.floor(now.getTime() / 1000));
    const body = '{"action":"pull","limit":20}';
    const nonce = 'aa11bb22cc33dd44ee55ff6600112233';
    const signature = signCommunityAliasSync(SECRET, ts, nonce, body);
    expect(await verifyCommunityAliasSyncRequest(db, SECRET, { timestamp: ts, nonce, signature, body }, now)).toBe('ok');
    expect(await verifyCommunityAliasSyncRequest(db, SECRET, { timestamp: ts, nonce, signature, body }, now)).toBe('replay');
    expect(await db.collection(COMMUNITY_ALIAS_SYNC_NONCES).countDocuments()).toBe(1);
    expect(await verifyCommunityAliasSyncRequest(db, SECRET, {
      timestamp: ts, nonce: 'bb11bb22cc33dd44ee55ff6600112233', signature, body: '{"action":"pull","limit":10}',
    }, now)).toBe('bad_signature');
    const staleTs = String(Math.floor(now.getTime() / 1000) - 900);
    const staleSig = signCommunityAliasSync(SECRET, staleTs, 'cc11bb22cc33dd44ee55ff6600112233', body);
    expect(await verifyCommunityAliasSyncRequest(db, SECRET, {
      timestamp: staleTs, nonce: 'cc11bb22cc33dd44ee55ff6600112233', signature: staleSig, body,
    }, now)).toBe('stale');
  });

  it('pull re-lee la autoridad, ack cierra tras commit y un ack perdido re-entrega idempotente', async () => {
    const db = connection().db('alias_sync_cycle');
    const { actors } = COMMUNITY_ALIAS_COLLECTIONS;
    const a = new ObjectId();
    await db.collection(actors).createIndex({ username: 1 }, { unique: true, sparse: true });
    await db.collection(actors).insertOne({ _id: a, username: 'luz_3' });
    await ensureCommunityAliasOutboxIndex(db);
    const day = new Date('2026-12-01T00:00:00Z');
    await changeCommunityAlias(connection(), db, a, 'luz_nueva', 0, day);

    const first = await collectCommunityAliasBatch(connection(), db, 20, () => day);
    expect(first.deliveries).toHaveLength(1);
    expect(first.deliveries[0].state).toMatchObject({ alias: 'luz_nueva', ownerRevision: 1 });
    expect(first.oldestPendingMs).toBe(0);

    // Commit SQL hecho pero ack perdido: la entrada sigue abierta tras el lease.
    const later = new Date(day.getTime() + 31_000);
    const again = await collectCommunityAliasBatch(connection(), db, 20, () => later);
    expect(again.deliveries.map((d) => d.eventId)).toEqual([first.deliveries[0].eventId]);
    expect(again.oldestPendingMs).toBe(31_000);

    expect(await acknowledgeCommunityAliasEvents(db, [first.deliveries[0].eventId], later)).toBe(1);
    expect(await acknowledgeCommunityAliasEvents(db, [first.deliveries[0].eventId], later)).toBe(0);
    expect(await acknowledgeCommunityAliasEvents(db, ['no-es-un-id', `${a.toHexString()}:abc`])).toBe(0);
    const empty = await collectCommunityAliasBatch(connection(), db, 20, () => later);
    expect(empty.deliveries).toHaveLength(0);
    expect(empty.oldestPendingMs).toBe(0);
  });
});
