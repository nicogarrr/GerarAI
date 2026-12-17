import type { ClientSession, Db, MongoClient, ObjectId } from 'mongodb';

import { normalizeUsername, validateUsername, validateUsernameForClaim } from '@/lib/auth/username-policy';

export const COMMUNITY_ALIAS_COLLECTIONS = {
  actors: 'user',
  slots: 'community_alias_slots',
  outbox: 'community_alias_outbox',
} as const;

export type CommunityAliasActor = {
  _id: ObjectId;
  username?: string;
  usernameChangedAt?: Date;
  communityAliasRevision?: number;
};

export type CommunityAliasSlot = {
  _id: string;
  ownerId: string | null;
  ownerRevision: number | null;
  version: number;
};

export type CommunityAliasEvent = {
  _id: string;
  ownerId: string;
  ownerRevision: number;
  released: { alias: string; version: number } | null;
  assigned: { alias: string; version: number } | null;
  createdAt: Date;
  availableAt: Date;
  attempts: number;
  completedAt: Date | null;
};

export class CommunityAliasConflict extends Error {}

export function incrementCommunityRevision(value: number): number {
  if (!Number.isSafeInteger(value) || value < 0 || value >= Number.MAX_SAFE_INTEGER) {
    throw new CommunityAliasConflict('Invalid community alias revision');
  }
  return value + 1;
}

/** The slot survives release. Revisions of two different owners never order the slot. */
export function nextCommunityAliasSlot(
  alias: string,
  current: CommunityAliasSlot | null,
  ownerId: string,
  ownerRevision: number,
  action: 'assign' | 'release',
): CommunityAliasSlot {
  if ((current && current._id !== alias) || (current?.ownerId && current.ownerId !== ownerId)) {
    throw new CommunityAliasConflict('Community alias owner changed');
  }
  return {
    _id: alias,
    ownerId: action === 'assign' ? ownerId : null,
    ownerRevision: action === 'assign' ? ownerRevision : null,
    version: incrementCommunityRevision(current?.version ?? 0),
  };
}

async function storeSlot(db: Db, session: ClientSession, next: CommunityAliasSlot, expected: CommunityAliasSlot | null) {
  const slots = db.collection<CommunityAliasSlot>(COMMUNITY_ALIAS_COLLECTIONS.slots);
  if (!expected) {
    await slots.insertOne(next, { session });
    return;
  }
  const saved = await slots.replaceOne({ _id: next._id, version: expected.version }, next, { session });
  if (saved.matchedCount !== 1) throw new CommunityAliasConflict('Community alias slot changed');
}

/** Record both slot transitions and durable work in the caller's actor transaction. */
export async function recordCommunityAliasChange(
  db: Db,
  session: ClientSession,
  { ownerId, ownerRevision, previousAlias, nextAlias, now }: {
    ownerId: string; ownerRevision: number; previousAlias: string | null; nextAlias: string | null; now: Date;
  },
): Promise<CommunityAliasEvent> {
  if (!session.inTransaction() || previousAlias === nextAlias) {
    throw new CommunityAliasConflict('Alias change requires a transaction and a new value');
  }
  const slots = db.collection<CommunityAliasSlot>(COMMUNITY_ALIAS_COLLECTIONS.slots);
  const outbox = db.collection<CommunityAliasEvent>(COMMUNITY_ALIAS_COLLECTIONS.outbox);
  const slotUpdates: Array<{ slot: CommunityAliasSlot; expected: CommunityAliasSlot | null }> = [];
  const writeSlot = async (alias: string | null, action: 'assign' | 'release') => {
    if (!alias) return null;
    const expected = await slots.findOne({ _id: alias }, { session });
    const slot = nextCommunityAliasSlot(alias, expected, ownerId, ownerRevision, action);
    slotUpdates.push({ slot, expected });
    return { alias, version: slot.version };
  };
  const released = await writeSlot(previousAlias, 'release');
  const assigned = await writeSlot(nextAlias, 'assign');
  for (const { slot, expected } of slotUpdates.sort((a, b) => a.slot._id.localeCompare(b.slot._id))) {
    await storeSlot(db, session, slot, expected);
  }
  const event: CommunityAliasEvent = {
    _id: `${ownerId}:${ownerRevision}`, ownerId, ownerRevision, released, assigned,
    createdAt: now, availableAt: now, attempts: 0, completedAt: null,
  };
  await outbox.insertOne(event, { session });
  return event;
}

/**
 * Write only the authenticated actor's alias, the affected slots and one outbox event.
 * Must use the same native Mongo client as `db`; deliberately no standalone fallback.
 * Not wired to Better Auth yet: activating this writer before all alias paths use the
 * same transaction and the existing unique index would create divergent authority.
 */
export async function changeCommunityAlias(
  client: MongoClient,
  db: Db,
  actorId: ObjectId,
  requestedAlias: string | null,
  expectedOwnerRevision: number,
  now = new Date(),
): Promise<CommunityAliasEvent | null> {
  const checked = requestedAlias == null ? null : validateUsername(requestedAlias);
  if (checked && !checked.ok) throw new CommunityAliasConflict('Invalid community alias');
  const nextAlias = checked?.ok ? checked.username : null;
  return client.withSession((session) => session.withTransaction(async () => {
    const actors = db.collection<CommunityAliasActor>(COMMUNITY_ALIAS_COLLECTIONS.actors);
    const actor = await actors.findOne({ _id: actorId }, { session });
    if (!actor) throw new CommunityAliasConflict('Community actor not found');
    const previousAlias = actor.username ? normalizeUsername(actor.username) : null;
    if (previousAlias === nextAlias) return null;
    // demo_* es del seed de Comunidad: no se puede reclamar (ver policy).
    if (nextAlias && !validateUsernameForClaim(nextAlias).ok) {
      throw new CommunityAliasConflict('Invalid community alias');
    }
    const ownerId = actorId.toHexString();
    const currentRevision = actor.communityAliasRevision ?? 0;
    if (currentRevision !== expectedOwnerRevision) throw new CommunityAliasConflict('Community alias owner revision changed');
    const ownerRevision = incrementCommunityRevision(currentRevision);
    if (nextAlias && await actors.findOne({ _id: { $ne: actorId }, username: nextAlias }, { session, projection: { _id: 1 } })) {
      throw new CommunityAliasConflict('Community alias already belongs to another actor');
    }
    const event = await recordCommunityAliasChange(db, session, {
      ownerId, ownerRevision, previousAlias, nextAlias, now,
    });
    const actorPatch = { usernameChangedAt: now, communityAliasRevision: ownerRevision };
    const result = await actors.updateOne({ _id: actorId }, nextAlias == null
      ? { $set: actorPatch, $unset: { username: '' } }
      : { $set: { ...actorPatch, username: nextAlias } }, { session });
    if (result.matchedCount !== 1) throw new CommunityAliasConflict('Community actor changed');
    return event;
  }, { readConcern: { level: 'snapshot' }, writeConcern: { w: 'majority' } }));
}
