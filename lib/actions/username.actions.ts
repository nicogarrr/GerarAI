'use server';

import { headers } from 'next/headers';

import { getAuth } from '@/lib/better-auth/auth';
import { callAuthEndpoint } from '@/lib/auth/endpoint';
import { normalizeUsername, validateUsername, validateUsernameForClaim } from '@/lib/auth/username-policy';
import { connectToDatabase } from '@/database/mongoose';
import { getT } from '@/lib/i18n/server';
import { AppError } from '@/lib/types/errors';

export type UsernameUpdateResult =
  | { ok: true; username: string }
  | { ok: false; message: string };

type SessionUser = {
  id: string;
  username?: unknown;
};

async function usersCollection() {
  const mongoose = await connectToDatabase();
  const db = mongoose?.connection?.db;
  if (!db) return null;
  return db.collection<SessionUser & { username?: string }>('user');
}

export type UsernameAvailability = 'free' | 'taken' | 'invalid' | 'unavailable' | 'current';

/**
 * ¿Está libre este nombre? Solo lectura: no asigna nada. Elegir sigue
 * siendo un gesto explícito de la persona en Ajustes (Guardar), y la
 * unicidad la sigue cerrando updateUsername + el índice único.
 */
export async function checkUsernameAvailability(raw: string): Promise<UsernameAvailability> {
  const auth = await getAuth();
  const session = await auth.api.getSession({ headers: await headers() });
  if (!session?.user?.id) return 'unavailable';
  const check = validateUsername(raw);
  if (!check.ok) return 'invalid';
  const user = session.user as SessionUser;
  if (typeof user.username === 'string' && normalizeUsername(user.username) === check.username) return 'current';
  // demo_* es del seed de Comunidad: no se puede reclamar (ver policy).
  if (!validateUsernameForClaim(raw).ok) return 'invalid';
  const users = await usersCollection();
  if (!users) return 'unavailable';
  const taken = await users.findOne({ username: check.username, _id: { $ne: user.id } } as Record<string, unknown>);
  return taken ? 'taken' : 'free';
}

/**
 * Editar el nombre de usuario público desde ajustes: se puede cambiar
 * cuando se quiera, siempre que el nuevo nombre esté libre. La validación
 * es la de lib/auth/username-policy (la misma del alta y del plugin). La
 * unicidad la comprueba aquí contra Mongo y la cierra el índice único
 * sparse: dos ediciones a la vez chocan en el índice y la segunda recibe
 * el mensaje de «en uso». El hook update.before sella usernameChangedAt
 * en la misma escritura que el cambio.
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
  // demo_* es del seed de Comunidad: no se puede reclamar (ver policy).
  if (!validateUsernameForClaim(raw).ok) {
    return { ok: false, message: t('auth.endpointErrors.usernameInvalid') };
  }
  const users = await usersCollection();
  if (!users) return { ok: false, message: t('auth.endpointErrors.unavailable') };
  const taken = await users.findOne({ username, _id: { $ne: user.id } } as Record<string, unknown>);
  if (taken) return { ok: false, message: t('auth.endpointErrors.usernameTaken') };

  try {
    await callAuthEndpoint('/update-user', { username });
  } catch (error) {
    // El plugin valida y el índice único cierra la carrera: el rechazo es
    // «en uso» salvo servicio caído; nunca el detalle interno.
    if (error instanceof AppError && error.statusCode === 503) {
      return { ok: false, message: t('auth.endpointErrors.unavailable') };
    }
    return { ok: false, message: t('auth.endpointErrors.usernameTaken') };
  }
  // El sello usernameChangedAt lo escribe el hook del plugin en la misma
  // escritura que el cambio: aquí no hay segunda escritura que pueda fallar.
  return { ok: true, username };
}
