import { ObjectId, type Db, type MongoClient } from 'mongodb';
import { randomUUID } from 'node:crypto';

import {
  COMMUNITY_ALIAS_COLLECTIONS,
  recordCommunityAliasChange,
  type CommunityAliasActor,
  type CommunityAliasEvent,
  type CommunityAliasSlot,
} from '@/lib/auth/community-alias-authority';
import { validateUsername } from '@/lib/auth/username-policy';

export type VerifiedCommunityAlias = {
  ownerId: string;
  ownerRevision: number;
  alias: string | null;
  slotVersion: number | null;
};

type PendingEvent = CommunityAliasEvent & { leaseId?: string };
const MAX_BATCH = 20;
const LEASE_MS = 30_000;

export async function ensureCommunityAliasOutboxIndex(db: Db) {
  await db.collection<PendingEvent>(COMMUNITY_ALIAS_COLLECTIONS.outbox).createIndex(
    { completedAt: 1, availableAt: 1, _id: 1 }, { name: 'community_alias_outbox_due' },
  );
  await db.collection<PendingEvent>(COMMUNITY_ALIAS_COLLECTIONS.outbox).createIndex(
    { ownerId: 1, ownerRevision: -1 }, { name: 'community_alias_outbox_owner_revision' },
  );
}

/** Verify the slot and both directions of the actor binding in one snapshot. */
export async function readVerifiedCommunityAliases(client: MongoClient, db: Db, aliases: readonly string[]) {
  const requested = [...new Set(aliases)];
  if (requested.length > 100 || requested.some((alias) => !/^[a-z0-9_]{3,20}$/.test(alias))) {
    throw new Error('Invalid community alias batch');
  }
  if (!requested.length) return [];
  return client.withSession((session) => session.withTransaction(async () => {
    const slots = await db.collection<CommunityAliasSlot>(COMMUNITY_ALIAS_COLLECTIONS.slots)
      .find({ _id: { $in: requested }, ownerId: { $ne: null } }, { session }).toArray();
    const ids = [...new Set(slots.map((slot) => slot.ownerId))].filter((id): id is string => !!id && /^[a-f0-9]{24}$/.test(id));
    const actors = await db.collection<CommunityAliasActor>(COMMUNITY_ALIAS_COLLECTIONS.actors)
      .find({ _id: { $in: ids.map((id) => new ObjectId(id)) } },
        { session, projection: { _id: 1, username: 1, communityAliasRevision: 1 } }).toArray();
    const byId = new Map(actors.map((actor) => [actor._id.toHexString(), actor]));
    return slots.flatMap((slot): VerifiedCommunityAlias[] => {
      if (!slot.ownerId || slot.ownerRevision == null) return [];
      const actor = byId.get(slot.ownerId);
      if (!actor || actor.username !== slot._id || actor.communityAliasRevision !== slot.ownerRevision) return [];
      return [{ ownerId: slot.ownerId, ownerRevision: slot.ownerRevision, alias: slot._id, slotVersion: slot.version }];
    });
  }, { readConcern: { level: 'snapshot' } }));
}

/** A final current read must agree with the exact claim used to fetch SQL. */
export function sameCommunityAliasBinding(first: VerifiedCommunityAlias, current: VerifiedCommunityAlias | undefined): boolean {
  return !!current && first.alias != null && first.alias === current.alias
    && first.ownerId === current.ownerId && first.ownerRevision === current.ownerRevision
    && first.slotVersion === current.slotVersion;
}

/**
 * Bounded resumable seeding for legacy actors with usernames and no previous
 * projection state. Persist `nextAfter` in the rollout caller. Run only after
 * every create/update/delete writer uses the transactional boundary. Do not
 * edit or expose ambiguous slots or old unsupported usernames.
 */
export async function seedLegacyCommunityAliasPage(
  client: MongoClient, db: Db, after: ObjectId | null, limit = 20,
) {
  if (!Number.isSafeInteger(limit) || limit < 1 || limit > 100) throw new Error('Invalid community alias seed batch');
  const actors = db.collection<CommunityAliasActor>(COMMUNITY_ALIAS_COLLECTIONS.actors);
  const slots = db.collection<CommunityAliasSlot>(COMMUNITY_ALIAS_COLLECTIONS.slots);
  const page = await actors.find({ ...(after ? { _id: { $gt: after } } : {}),
    username: { $type: 'string' }, communityAliasRevision: { $exists: false },
  }, { projection: { _id: 1 } }).sort({ _id: 1 }).limit(limit + 1).toArray();
  const outcome = { seeded: 0, alreadyChanged: 0, quarantined: 0,
    nextAfter: page.length > limit ? page[limit - 1]._id : null };
  for (const { _id } of page.slice(0, limit)) {
    const result = await client.withSession((session) => session.withTransaction(async () => {
      const actor = await actors.findOne({ _id }, { session });
      if (!actor?.username || actor.communityAliasRevision !== undefined) return 'alreadyChanged';
      const checked = validateUsername(actor.username);
      if (!checked.ok || checked.username !== actor.username || await slots.findOne({ _id: checked.username }, { session })) {
        return 'quarantined';
      }
      // The binding has already been confirmed by the unique username index.
      // A concurrent rename touches this same actor and conflicts/retries.
      const saved = await actors.updateOne({ _id, username: actor.username, communityAliasRevision: { $exists: false } },
        { $set: { communityAliasRevision: 1 } }, { session });
      if (saved.matchedCount !== 1) return 'alreadyChanged';
      await recordCommunityAliasChange(db, session, {
        ownerId: _id.toHexString(), ownerRevision: 1, previousAlias: null, nextAlias: checked.username, now: new Date(),
      });
      return 'seeded';
    }, { readConcern: { level: 'snapshot' }, writeConcern: { w: 'majority' } }));
    outcome[result] += 1;
  }
  return outcome;
}

export async function authoritativeCommunityAliasEvent(client: MongoClient, db: Db, event: PendingEvent): Promise<VerifiedCommunityAlias | 'superseded' | 'retry'> {
  if (!/^[a-f0-9]{24}$/.test(event.ownerId)) return 'retry';
  return client.withSession((session) => session.withTransaction(async () => {
    const actor = await db.collection<CommunityAliasActor>(COMMUNITY_ALIAS_COLLECTIONS.actors)
      .findOne({ _id: new ObjectId(event.ownerId) }, { session, projection: { _id: 1, username: 1, communityAliasRevision: 1 } });
    if (actor && actor.communityAliasRevision !== event.ownerRevision) {
      return (actor.communityAliasRevision ?? 0) > event.ownerRevision ? 'superseded' : 'retry';
    }
    if (!actor) {
      const latest = await db.collection<PendingEvent>(COMMUNITY_ALIAS_COLLECTIONS.outbox)
        .findOne({ ownerId: event.ownerId }, { session, sort: { ownerRevision: -1 }, projection: { _id: 1 } });
      if (latest?._id !== event._id) return 'superseded';
      if (event.assigned) return 'retry';
    }
    if (!event.assigned) {
      if (actor?.username) return 'retry';
      return { ownerId: event.ownerId, ownerRevision: event.ownerRevision, alias: null, slotVersion: null };
    }
    const { alias, version } = event.assigned;
    const slot = await db.collection<CommunityAliasSlot>(COMMUNITY_ALIAS_COLLECTIONS.slots)
      .findOne({ _id: alias, ownerId: event.ownerId, ownerRevision: event.ownerRevision, version }, { session });
    if (!slot || actor?.username !== alias) return 'retry';
    return { ownerId: event.ownerId, ownerRevision: event.ownerRevision, alias, slotVersion: version };
  }, { readConcern: { level: 'snapshot' } }));
}

export type CollectedAliasDelivery = { eventId: string; state: VerifiedCommunityAlias };

/**
 * Lease a due batch and resolve each entry against current authority, leaving
 * verified entries leased until the caller acknowledges its SQL commit. The
 * durable outbox is the retry source across scheduler restarts: an ack lost
 * after commit just makes the next pull re-deliver an idempotent no-op.
 */
export async function collectCommunityAliasBatch(
  client: MongoClient,
  db: Db,
  maxEvents = MAX_BATCH,
  clock: () => Date = () => new Date(),
): Promise<{ deliveries: CollectedAliasDelivery[]; counts: Record<string, number>; oldestPendingMs: number }> {
  const limit = Math.max(0, Math.min(MAX_BATCH, Math.trunc(maxEvents)));
  const outbox = db.collection<PendingEvent>(COMMUNITY_ALIAS_COLLECTIONS.outbox);
  const deliveries: CollectedAliasDelivery[] = [];
  const counts = { collected: 0, superseded: 0, deferred: 0, lostLease: 0 };
  for (let count = 0; count < limit; count += 1) {
    const leaseId = randomUUID();
    const now = clock();
    const event = await outbox.findOneAndUpdate({ completedAt: null, availableAt: { $lte: now } }, {
      $set: { leaseId, availableAt: new Date(now.getTime() + LEASE_MS) }, $inc: { attempts: 1 },
    }, { sort: { availableAt: 1, _id: 1 }, returnDocument: 'after' });
    if (!event) break;
    const guarded = { _id: event._id, leaseId, completedAt: null };
    let state: VerifiedCommunityAlias | 'superseded' | 'retry' = 'retry';
    try {
      state = await authoritativeCommunityAliasEvent(client, db, event);
    } catch {
      state = 'retry';
    }
    if (state !== 'superseded' && state !== 'retry') {
      deliveries.push({ eventId: event._id, state });
      counts.collected += 1;
      continue;
    }
    const settled = state === 'superseded'
      ? await outbox.updateOne(guarded, { $set: { completedAt: clock() }, $unset: { leaseId: '' } })
      : await outbox.updateOne(guarded, {
        $set: { availableAt: new Date(clock().getTime() + Math.min(3_600_000, 1000 * (2 ** Math.min(event.attempts, 12)))) },
        $unset: { leaseId: '' },
      });
    if (settled.matchedCount === 1) counts[state === 'superseded' ? 'superseded' : 'deferred'] += 1;
    else counts.lostLease += 1;
  }
  const oldest = await outbox.find({ completedAt: null }, { projection: { createdAt: 1 } })
    .sort({ createdAt: 1 }).limit(1).next();
  const oldestPendingMs = oldest ? Math.max(0, clock().getTime() - oldest.createdAt.getTime()) : 0;
  return { deliveries, counts, oldestPendingMs };
}

/** Acknowledge SQL commits. Idempotent: only still-open entries move. */
export async function acknowledgeCommunityAliasEvents(db: Db, eventIds: readonly string[], now = new Date()) {
  const ids = [...new Set(eventIds)].filter((id) => /^[a-f0-9]{24}:[0-9]+$/.test(id)).slice(0, 100);
  if (!ids.length) return 0;
  const result = await db.collection<PendingEvent>(COMMUNITY_ALIAS_COLLECTIONS.outbox).updateMany(
    { _id: { $in: ids }, completedAt: null },
    { $set: { completedAt: now }, $unset: { leaseId: '' } },
  );
  return result.modifiedCount;
}

/** Delivery only acknowledges SQL after its caller committed; expired leases are recoverable. */
export async function reconcileCommunityAliasBatch(
  client: MongoClient,
  db: Db,
  applyCommittedProjection: (state: VerifiedCommunityAlias) => Promise<void>,
  maxEvents = MAX_BATCH,
  clock: () => Date = () => new Date(),
) {
  const limit = Math.max(0, Math.min(MAX_BATCH, Math.trunc(maxEvents)));
  const outbox = db.collection<PendingEvent>(COMMUNITY_ALIAS_COLLECTIONS.outbox);
  const outcome = { delivered: 0, superseded: 0, deferred: 0, lostLease: 0 };
  for (let count = 0; count < limit; count += 1) {
    const leaseId = randomUUID();
    const now = clock();
    const event = await outbox.findOneAndUpdate({ completedAt: null, availableAt: { $lte: now } }, {
      $set: { leaseId, availableAt: new Date(now.getTime() + LEASE_MS) }, $inc: { attempts: 1 },
    }, { sort: { availableAt: 1, _id: 1 }, returnDocument: 'after' });
    if (!event) break;
    const guarded = { _id: event._id, leaseId, completedAt: null };
    let result: 'delivered' | 'superseded' | 'deferred' = 'deferred';
    try {
      const state = await authoritativeCommunityAliasEvent(client, db, event);
      if (state === 'superseded') result = 'superseded';
      else if (state !== 'retry') {
        await applyCommittedProjection(state);
        result = 'delivered';
      }
    } catch {
      // Keep the durable entry, without writing alias/account values to worker logs.
    }
    const settled = result === 'deferred'
      ? await outbox.updateOne(guarded, {
        $set: { availableAt: new Date(clock().getTime() + Math.min(3_600_000, 1000 * (2 ** Math.min(event.attempts, 12)))) },
        $unset: { leaseId: '' },
      })
      : await outbox.updateOne(guarded, { $set: { completedAt: clock() }, $unset: { leaseId: '' } });
    if (settled.matchedCount === 1) outcome[result] += 1;
    else outcome.lostLease += 1;
  }
  return outcome;
}
