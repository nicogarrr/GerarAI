// @vitest-environment node
import { afterAll, beforeAll, describe, expect, it } from 'vitest';
import { MongoClient, ObjectId, type Db } from 'mongodb';
import { MongoMemoryReplSet } from 'mongodb-memory-server';

import {
  changeCommunityAlias,
  COMMUNITY_ALIAS_COLLECTIONS,
  nextCommunityAliasSlot,
  type CommunityAliasEvent,
  type CommunityAliasSlot,
} from '@/lib/auth/community-alias-authority';

import {
  ensureCommunityAliasOutboxIndex,
  readVerifiedCommunityAliases,
  reconcileCommunityAliasBatch,
  sameCommunityAliasBinding,
  seedLegacyCommunityAliasPage,
} from '@/lib/auth/community-alias-reconciler';

const { actors, slots, outbox } = COMMUNITY_ALIAS_COLLECTIONS;

it('a slot counts release and reassignment across independent owner revisions', () => {
  const a1 = nextCommunityAliasSlot('luz_3', null, 'A', 9, 'assign');
  const empty1 = nextCommunityAliasSlot('luz_3', a1, 'A', 10, 'release');
  const b = nextCommunityAliasSlot('luz_3', empty1, 'B', 1, 'assign');
  const empty2 = nextCommunityAliasSlot('luz_3', b, 'B', 2, 'release');
  const a2 = nextCommunityAliasSlot('luz_3', empty2, 'A', 11, 'assign');
  expect([a1, empty1, b, empty2, a2].map((slot) => slot.version)).toEqual([1, 2, 3, 4, 5]);
  expect([empty1.ownerId, empty2.ownerId]).toEqual([null, null]);
  expect(() => nextCommunityAliasSlot('luz_3', b, 'A', 11, 'assign')).toThrow('owner changed');
});

// Dedicated replica-set gate; unit test runs without fetching a binary or contacting Mongo.
describe.runIf(process.env.RUN_COMMUNITY_ALIAS_MONGO_TESTS === '1')('community alias native transaction', () => {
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

  async function fixture(database: string): Promise<{ db: Db; a: ObjectId; b: ObjectId }> {
    const db = connection().db(database);
    const a = new ObjectId();
    const b = new ObjectId();
    await db.collection(actors).createIndex({ username: 1 }, { unique: true, sparse: true });
    await db.createCollection(slots);
    await db.createCollection(outbox);
    await db.collection(actors).insertMany([
      { _id: a, marker: 'A', username: 'luz_3' }, { _id: b, marker: 'B' },
    ]);
    return { db, a, b };
  }

  it('seeds a legacy release, orders A→B→A and does not touch a different actor', async () => {
    const { db, a, b } = await fixture('alias_order');
    const originalB = await db.collection(actors).findOne({ _id: b });
    const first = await changeCommunityAlias(connection(), db, a, 'luz_nueva', 0);
    expect(first?.released).toEqual({ alias: 'luz_3', version: 1 });
    expect(await db.collection(actors).findOne({ _id: b })).toEqual(originalB);
    const second = await changeCommunityAlias(connection(), db, b, 'luz_3', 0);
    expect(second?.assigned).toEqual({ alias: 'luz_3', version: 2 });
    await changeCommunityAlias(connection(), db, b, null, 1);
    const last = await changeCommunityAlias(connection(), db, a, 'luz_3', 1);
    expect(last?.assigned).toEqual({ alias: 'luz_3', version: 4 });
    expect(await changeCommunityAlias(connection(), db, a, '  LUZ_3 ', 2)).toBeNull();
    await expect(changeCommunityAlias(connection(), db, a, 'luz_nueva', 1)).rejects.toThrow('revision changed');
    expect(await db.collection<CommunityAliasSlot>(slots).findOne({ _id: 'luz_3' })).toMatchObject({
      ownerId: a.toHexString(), ownerRevision: 2, version: 4,
    });
    expect(await db.collection<CommunityAliasEvent>(outbox).countDocuments()).toBe(4);
  });

  it('rolls owner and slots back if the outbox cannot be written', async () => {
    const { db, a } = await fixture('alias_rollback');
    await db.collection<{ _id: string }>(outbox).insertOne({ _id: `${a.toHexString()}:1` });
    await expect(changeCommunityAlias(connection(), db, a, 'luz_nueva', 0)).rejects.toMatchObject({ code: 11000 });
    expect(await db.collection(actors).findOne({ _id: a })).toMatchObject({ username: 'luz_3' });
    expect(await db.collection(slots).countDocuments()).toBe(0);
    expect(await db.collection(outbox).countDocuments()).toBe(1);
  });

  it('allows only one concurrent claimant for an available alias', async () => {
    const { db, a, b } = await fixture('alias_concurrent');
    const claims = await Promise.allSettled([
      changeCommunityAlias(connection(), db, a, 'nuevo', 0),
      changeCommunityAlias(connection(), db, b, 'nuevo', 0),
    ]);
    expect(claims.filter((result) => result.status === 'fulfilled')).toHaveLength(1);
    expect(await db.collection(actors).countDocuments({ username: 'nuevo' })).toBe(1);
    expect(await db.collection<CommunityAliasSlot>(slots).findOne({ _id: 'nuevo' })).toMatchObject({ version: 1 });
    expect(await db.collection(outbox).countDocuments()).toBe(1);
  });

  it('does not acknowledge failed SQL delivery and ignores older events across A→B→A', async () => {
    const { db, a, b } = await fixture('alias_reconciler');
    await ensureCommunityAliasOutboxIndex(db);
    const day = new Date('2026-12-01T00:00:00Z');
    await changeCommunityAlias(connection(), db, a, 'luz_nueva', 0, day);
    await changeCommunityAlias(connection(), db, b, 'luz_3', 0, day);
    await changeCommunityAlias(connection(), db, b, null, 1, day);
    await changeCommunityAlias(connection(), db, a, 'luz_3', 1, day);
    expect(await readVerifiedCommunityAliases(connection(), db, ['luz_3', 'luz_nueva'])).toEqual([{
      ownerId: a.toHexString(), ownerRevision: 2, alias: 'luz_3', slotVersion: 4,
    }]);
    const result = await reconcileCommunityAliasBatch(connection(), db, async () => { throw new Error('SQL unavailable'); }, 20, () => day);
    expect(result).toMatchObject({ deferred: 2, superseded: 2, delivered: 0 });
    expect(await db.collection<CommunityAliasEvent>(outbox).countDocuments({ completedAt: null })).toBe(2);
    const seen: string[] = [];
    const apply = async (state: { alias: string | null; ownerId: string }) => { seen.push(`${state.ownerId}:${state.alias}`); };
    const next = new Date(day.getTime() + 3000);
    const deliveries = await Promise.all([
      reconcileCommunityAliasBatch(connection(), db, apply, 20, () => next),
      reconcileCommunityAliasBatch(connection(), db, apply, 20, () => next),
    ]);
    expect(deliveries.reduce((n, result) => n + result.delivered, 0)).toBe(2);
    expect(seen.sort()).toEqual([`${a.toHexString()}:luz_3`, `${b.toHexString()}:null`].sort());
    expect(await db.collection<CommunityAliasEvent>(outbox).countDocuments({ completedAt: null })).toBe(0);
  });


  it('backfills confirmed legacy aliases without taking over ambiguous slots', async () => {
    const { db, a, b } = await fixture('alias_seed');
    await db.collection(actors).updateOne({ _id: b }, { $set: { username: 'old_b' } });
    await db.collection<CommunityAliasSlot>(slots).insertOne({ _id: 'old_b', ownerId: null, ownerRevision: null, version: 8 });
    const page1 = await seedLegacyCommunityAliasPage(connection(), db, null, 1);
    expect(page1).toMatchObject({ seeded: 1, quarantined: 0 });
    const claim = (await readVerifiedCommunityAliases(connection(), db, ['luz_3']))[0];
    expect(claim).toMatchObject({ ownerId: a.toHexString(), ownerRevision: 1, slotVersion: 1 });
    expect(sameCommunityAliasBinding(claim, { ...claim })).toBe(true);
    expect(sameCommunityAliasBinding(claim, { ...claim, slotVersion: 3 })).toBe(false);
    const page2 = await seedLegacyCommunityAliasPage(connection(), db, page1.nextAfter, 1);
    expect(page2).toMatchObject({ seeded: 0, quarantined: 1, nextAfter: null });
    expect(await db.collection(actors).findOne({ _id: b })).not.toHaveProperty('communityAliasRevision');
    expect(await db.collection<CommunityAliasSlot>(slots).findOne({ _id: 'old_b' })).toMatchObject({ ownerId: null, version: 8 });
    expect(await readVerifiedCommunityAliases(connection(), db, ['old_b'])).toEqual([]);
  });

});
