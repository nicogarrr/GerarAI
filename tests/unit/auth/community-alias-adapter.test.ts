// @vitest-environment node
import { mongodbAdapter } from 'better-auth/adapters/mongodb';
import { MongoClient, ObjectId } from 'mongodb';
import { MongoMemoryReplSet } from 'mongodb-memory-server';
import { expect, it, vi } from 'vitest';

import { COMMUNITY_ALIAS_COLLECTIONS, type CommunityAliasEvent, type CommunityAliasSlot } from '@/lib/auth/community-alias-authority';
import { communityAliasMongoDb } from '@/lib/auth/community-alias-mongo-adapter';

vi.mock('@/database/mongoose', () => ({ connectToDatabase: vi.fn(async () => null) }));
vi.mock('better-auth/next-js', () => ({ nextCookies: () => ({ id: 'test-next-cookies' }) }));
vi.mock('@/lib/auth/approval-notify', () => ({ notifyPendingAccount: vi.fn(async () => false) }));
vi.mock('@/database/models/account-approval.model', () => ({ AccountApproval: { create: vi.fn(async () => ({ _id: 'approval-test' })) } }));
vi.mock('@/lib/auth/email', () => ({ isPasswordResetEmailConfigured: () => false }));

import { createAuthInstance } from '@/lib/better-auth/auth';

it.runIf(process.env.RUN_COMMUNITY_ALIAS_MONGO_TESTS === '1')('Better Auth HTTP signup and rename write the native slot and outbox in one transaction', async () => {
  const server = await MongoMemoryReplSet.create({ replSet: { count: 1 } });
  const client = await MongoClient.connect(server.getUri());
  try {
    const db = client.db('alias_http');
    const { actors, slots, outbox } = COMMUNITY_ALIAS_COLLECTIONS;
    await db.collection(actors).createIndex({ username: 1 }, { unique: true, sparse: true, name: 'user_username_unique' });
    await db.createCollection(slots);
    await db.createCollection(outbox);
    const wrapped = process.env.COMMUNITY_ALIAS_TEST_UNWRAPPED === '1' ? db : communityAliasMongoDb(db, client);
    const auth = createAuthInstance(mongodbAdapter(wrapped, { client }));
    const send = (path: string, body: unknown, cookie?: string) => auth.handler(new Request(`http://localhost:3000/api/auth${path}`, {
      method: 'POST', headers: { 'content-type': 'application/json', origin: 'http://localhost:3000', ...(cookie ? { cookie } : {}) },
      body: JSON.stringify(body),
    }));
    const input = { name: 'Usuario de prueba', email: 'alias-holder@example.test', password: 'test-password-123', acceptTerms: true };
    const signed = await send('/sign-up/email', { ...input, username: 'luz_3' });
    expect(signed.status, await signed.clone().text()).toBe(200);
    const old = await db.collection(actors).findOne({ username: 'luz_3' });
    expect(old?.communityAliasRevision).toBe(1);
    expect(await db.collection<CommunityAliasSlot>(slots).findOne({ _id: 'luz_3' })).toMatchObject({ version: 1 });
    const login = await send('/sign-in/email', { email: input.email, password: input.password });
    expect(login.status, await login.clone().text()).toBe(200);
    const cookie = login.headers.get('set-cookie') ?? '';
    const update = await send('/update-user', { username: 'luz_nueva', name: 'Nombre nuevo' }, cookie);
    expect(update.status, await update.clone().text()).toBe(200);
    expect(await db.collection(actors).findOne({ username: 'luz_nueva' })).toMatchObject({ name: 'Nombre nuevo', communityAliasRevision: 2 });
    expect(await db.collection<CommunityAliasSlot>(slots).findOne({ _id: 'luz_3' })).toMatchObject({ version: 2, ownerId: null });
    expect(await db.collection<CommunityAliasSlot>(slots).findOne({ _id: 'luz_nueva' })).toMatchObject({ version: 1, ownerId: String(old?._id), ownerRevision: 2 });
    expect(await db.collection<CommunityAliasEvent>(outbox).countDocuments()).toBe(2);
    // Better Auth's account deletion currently calls native deleteMany on a single user ID.
    const removed = await wrapped.collection(actors).deleteMany({ _id: new ObjectId(String(old?._id)) });
    expect(removed.deletedCount).toBe(1);
    expect(await db.collection<CommunityAliasSlot>(slots).findOne({ _id: 'luz_nueva' })).toMatchObject({ version: 2, ownerId: null });
    expect(await db.collection<CommunityAliasEvent>(outbox).countDocuments()).toBe(3);
  } finally {
    await client.close();
    await server.stop();
  }
}, 60_000);
