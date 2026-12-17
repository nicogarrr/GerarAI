import { MongoServerError, type ClientSession, type Db, type Document, type MongoClient, type ObjectId } from 'mongodb';

import {
  COMMUNITY_ALIAS_COLLECTIONS,
  CommunityAliasConflict,
  incrementCommunityRevision,
  recordCommunityAliasChange,
  type CommunityAliasActor,
} from '@/lib/auth/community-alias-authority';
import { normalizeUsername, validateUsername, validateUsernameForClaim } from '@/lib/auth/username-policy';

const TRANSACTION_OPTIONS = {
  readConcern: { level: 'snapshot' },
  writeConcern: { w: 'majority' },
} as const;

function aliasOf(value: unknown, current?: string | null): string | null {
  if (value == null) return null;
  if (typeof value !== 'string') throw new CommunityAliasConflict('Invalid community alias');
  const checked = validateUsername(value);
  if (!checked.ok) throw new CommunityAliasConflict('Invalid community alias');
  // demo_* es del seed de Comunidad: no se puede reclamar (ver policy);
  // conservar el que ya era tuyo no es reclamarlo.
  if (checked.username !== current && !validateUsernameForClaim(value).ok) {
    throw new CommunityAliasConflict('Invalid community alias');
  }
  return checked.username;
}

/** A concurrent insert of an initially empty slot races like the username index. */
function normalizeSlotCollision(error: unknown): never {
  if (error instanceof MongoServerError && error.code === 11000
      && error.message.includes(COMMUNITY_ALIAS_COLLECTIONS.slots)) {
    throw new MongoServerError({ code: 11000, keyPattern: { username: 1 }, message: 'Duplicate community alias' });
  }
  throw error;
}

/**
 * Native Mongo boundary for Better Auth's user writes. It keeps the adapter's
 * validation, field transforms, hooks and return convention. Pass the same
 * client as `db` and use it for the adapter's transaction option too.
 * Requires replica-set transactions. No public reader is switched by this layer.
 */
export function communityAliasMongoDb(db: Db, client: MongoClient): Db {
  const actorName = COMMUNITY_ALIAS_COLLECTIONS.actors;
  const actors = db.collection<CommunityAliasActor>(actorName);
  const inTransaction = async <T>(candidate: ClientSession | undefined, fn: (session: ClientSession) => Promise<T>) => {
    try {
      if (candidate?.inTransaction()) return await fn(candidate);
      return await client.withSession((session) => session.withTransaction(() => fn(session), TRANSACTION_OPTIONS));
    } catch (error) {
      normalizeSlotCollision(error);
    }
  };
  const record = async (session: ClientSession, actor: Pick<CommunityAliasActor, '_id' | 'communityAliasRevision'>,
                        previousAlias: string | null, nextAlias: string | null) => {
    const ownerRevision = incrementCommunityRevision(actor.communityAliasRevision ?? 0);
    await recordCommunityAliasChange(db, session, {
      ownerId: actor._id.toHexString(), ownerRevision, previousAlias, nextAlias, now: new Date(),
    });
    return ownerRevision;
  };
  const wrapped = new Proxy(actors, {
    get(target, prop) {
      if (prop === 'insertOne') {
        return async (document: Document, options?: { session?: ClientSession }) => {
          const alias = aliasOf(document.username);
          if (alias == null) return target.insertOne(document as CommunityAliasActor, options);
          return inTransaction(options?.session, async (session) => {
            const data = { ...document, username: alias, communityAliasRevision: 1 } as CommunityAliasActor;
            const saved = await target.insertOne(data, { ...options, session });
            await record(session, { _id: saved.insertedId }, null, alias);
            return saved;
          });
        };
      }
      if (prop === 'findOneAndUpdate') {
        return async (filter: Document, update: Document, options: Document = {}) => {
          if (!Object.hasOwn(update.$set ?? {}, 'username') && !Object.hasOwn(update.$unset ?? {}, 'username')) {
            return target.findOneAndUpdate(filter, update, options);
          }
          return inTransaction(options.session, async (session) => {
            const current = await target.findOne(filter, { session });
            if (!current) return target.findOneAndUpdate(filter, update, { ...options, session });
            const previous = current.username ? normalizeUsername(current.username) : null;
            const next = aliasOf(update.$set?.username, previous);
            const patch: Document = { ...update, $set: { ...update.$set } };
            if (next == null) {
              delete patch.$set.username;
              patch.$unset = { ...update.$unset, username: '' };
            } else {
              patch.$set.username = next;
            }
            if (next !== previous) patch.$set.communityAliasRevision = await record(session, current, previous, next);
            return target.findOneAndUpdate({ $and: [filter, { _id: current._id }] }, patch, { ...options, session });
          });
        };
      }
      if (prop === 'deleteOne' || prop === 'deleteMany') {
        return async (filter: Document, options: Document = {}) => inTransaction(options.session, async (session) => {
          const candidates = await target.find(filter, { session,
            projection: { _id: 1, username: 1, communityAliasRevision: 1 },
          }).limit(2).toArray();
          if (candidates.length > 1) throw new CommunityAliasConflict('Bulk deletion cannot mutate alias ownership');
          const current = candidates[0];
          if (!current) return { acknowledged: true, deletedCount: 0 };
          const result = await target.deleteOne({ $and: [filter, { _id: current._id as ObjectId }] }, { ...options, session });
          if (result.deletedCount === 1 && current.username) {
            await record(session, current, normalizeUsername(current.username), null);
          }
          return result;
        });
      }
      if (['replaceOne', 'bulkWrite', 'insertMany', 'findOneAndDelete'].includes(String(prop))) {
        return () => { throw new CommunityAliasConflict('Unsupported community alias write boundary'); };
      }
      if (prop === 'updateOne' || prop === 'updateMany') {
        return (filter: Document, update: Document, options?: Document) => {
          if (Array.isArray(update) || Object.values(update).some((part) => part && typeof part === 'object' && Object.hasOwn(part, 'username'))) {
            throw new CommunityAliasConflict('Unsupported community alias update');
          }
          return target[prop](filter, update, options);
        };
      }
      const value: unknown = Reflect.get(target, prop, target);
      return typeof value === 'function' ? value.bind(target) : value;
    },
  });
  return new Proxy(db, {
    get(target, prop) {
      if (prop === 'collection') return (name: string, options?: Document) => name === actorName
        ? wrapped
        : target.collection(name, options);
      const value: unknown = Reflect.get(target, prop, target);
      return typeof value === 'function' ? value.bind(target) : value;
    },
  });
}
