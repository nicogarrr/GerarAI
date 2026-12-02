'use server';

import { headers } from 'next/headers';

import { getAuth } from '@/lib/better-auth/auth';
import { callAuthEndpoint } from '@/lib/auth/endpoint';
import { normalizeUsername, USERNAME_CHANGE_COOLDOWN_CODE, USERNAME_CHANGE_COOLDOWN_MS, validateUsername } from '@/lib/auth/username-policy';
import { connectToDatabase } from '@/database/mongoose';
import { getT } from '@/lib/i18n/server';
import { AppError } from '@/lib/types/errors';

export type UsernameUpdateResult =
  | { ok: true; username: string }
  | { ok: false; message: string };

type SessionUser = {
  id: string;
  username?: unknown;
  usernameChangedAt?: unknown;
};

async function usersCollection() {
  const mongoose = await connectToDatabase();
  const db = mongoose?.connection?.db;
  if (!db) return null;
  return db.collection<SessionUser & { username?: string }>('user');
}

/**
 * Editar el nombre de usuario público desde ajustes. La validación es la de
 * lib/auth/username-policy (la misma del alta y del plugin). La unicidad la
 * comprueba aquí contra Mongo y la cierra el índice único sparse: dos ediciones
 * a la vez chocan en el índice y la segunda recibe el mensaje de «en uso».
 * El cooldown se comprueba aquí para dar la fecha y lo impone de forma dura el
 * hook update.before del plugin (lib/better-auth/auth), que también sella
 * usernameChangedAt en la misma escritura.
 */
export async function updateUsername(raw: string): Promise<UsernameUpdateResult> {
  const t = await getT();
  const auth = await getAuth();
  const session = await auth.api.getSession({ headers: await headers() });
  if (!session?.user?.id) return { ok: false, message: t('ui.thesisCommunity.signIn') };

  const check = validateUsername(raw);
  if (!check.ok) return { ok: false, message: t('auth.endpointErrors.usernameInvalid') };
  const username = check.username;

  const user = session.user as SessionUser;
  if (typeof user.username === 'string' && normalizeUsername(user.username) === username) {
    return { ok: true, username };
  }
  const changedAt = user.usernameChangedAt instanceof Date
    ? user.usernameChangedAt
    : typeof user.usernameChangedAt === 'string' ? new Date(user.usernameChangedAt) : null;
  if (changedAt && Date.now() - changedAt.getTime() < USERNAME_CHANGE_COOLDOWN_MS) {
    const next = new Date(changedAt.getTime() + USERNAME_CHANGE_COOLDOWN_MS);
    return { ok: false, message: t('settings.username.cooldown', { date: next.toISOString().slice(0, 10) }) };
  }

  const users = await usersCollection();
  if (!users) return { ok: false, message: t('auth.endpointErrors.unavailable') };
  const taken = await users.findOne({ username, _id: { $ne: user.id } } as Record<string, unknown>);
  if (taken) return { ok: false, message: t('auth.endpointErrors.usernameTaken') };

  try {
    await callAuthEndpoint('/update-user', { username });
  } catch (error) {
    // El plugin valida, su hook cierra el cooldown duro y el índice cierra la
    // carrera: el rechazo es «en uso» salvo servicio caído o cooldown (copia
    // propia mapeada en lib/auth/endpoint); nunca el detalle interno.
    if (error instanceof AppError && error.statusCode === 503) {
      return { ok: false, message: t('auth.endpointErrors.unavailable') };
    }
    if (error instanceof AppError && error.code === `AUTH_ENDPOINT_${USERNAME_CHANGE_COOLDOWN_CODE}`) {
      return { ok: false, message: error.message };
    }
    return { ok: false, message: t('auth.endpointErrors.usernameTaken') };
  }
  // El sello usernameChangedAt lo escribe el hook del plugin en la misma
  // escritura que el cambio: aquí no hay segunda escritura que pueda fallar.
  return { ok: true, username };
}
