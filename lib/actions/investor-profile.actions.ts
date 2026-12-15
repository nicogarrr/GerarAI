'use server';

import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { backendMessageForRequest } from '@/lib/research/backend-error-locale';
import { jsonBody, researchRequest } from '@/lib/research/client';
import { AppError } from '@/lib/types/errors';
import type { SharedList } from '@/lib/actions/shared-lists.actions';

/**
 * Perfil inversor opt-in: cartera pública (solo símbolos y pesos), seguir
 * inversor y copiar cartera sin órdenes. Las reglas de privacidad las
 * impone el backend (sin opt-in, 404); aquí solo se transporta la llamada.
 * Las lecturas devuelven null si el perfil no existe, es privado o el
 * motor no responde: la página lo muestra como no disponible.
 */

export type ProfileSettings = {
  username: string | null;
  bio: string;
  profile_public: boolean;
  portfolio_public: boolean;
  exists: boolean;
};

export type PortfolioWeight = {
  symbol: string;
  company: string | null;
  weight_pct: number | null;
};

export type InvestorProfile = {
  username: string;
  bio: string;
  mine: boolean;
  following: boolean;
  followers: number;
  following_count: number;
  portfolio_public: boolean;
  portfolio: {
    items: PortfolioWeight[];
    note: string;
    weights_unavailable_reason?: 'mixed_valuation_bases' | null;
  } | null;
  theses: {
    ticker: string;
    company: string | null;
    version: number;
    rating: string;
    updated_at: string;
  }[];
  lists: SharedList[];
  updated_at: string;
};

export type ProfileSummary = {
  username: string;
  bio: string;
  mine: boolean;
  following: boolean;
  followers: number;
  portfolio_public: boolean;
};

export type CopyPortfolioResult = {
  added: number;
  already: number;
  author: string;
  items: PortfolioWeight[];
  orders_placed: boolean;
};

type Result<T> = { ok: true; data: T } | { ok: false; status?: number; message?: string };

async function run<T>(task: () => Promise<T>): Promise<Result<T>> {
  try {
    await requireAuthenticatedUser();
    return { ok: true, data: await task() };
  } catch (error) {
    if (!(error instanceof AppError)) return { ok: false };
    const status = error.statusCode;
    if (status >= 400 && status < 500 && status !== 401 && error.code !== 'EXTERNAL_API_ERROR') {
      return { ok: false, status, message: await backendMessageForRequest(error.message) };
    }
    return { ok: false, status };
  }
}

const profilePath = (username: string) =>
  `/api/community/profiles/${encodeURIComponent(username.trim().toLowerCase())}`;

function checkedSettings(data: ProfileSettings): ProfileSettings {
  if (
    !data || (data.username !== null && (typeof data.username !== 'string' || !data.username.trim()))
    || typeof data.bio !== 'string' || typeof data.profile_public !== 'boolean'
    || typeof data.portfolio_public !== 'boolean'
  ) throw new Error('profile settings');
  return { ...data, portfolio_public: data.profile_public && data.portfolio_public };
}

export async function getMyProfileSettings() {
  return run(async () => checkedSettings(await researchRequest<ProfileSettings>('/api/community/profile/me', {
    fast: true, retryOnTimeout: false,
  })));
}

export async function updateMyProfileSettings(input: {
  bio: string;
  profile_public: boolean;
  portfolio_public: boolean;
}) {
  return run(async () => {
    if (
      typeof input?.bio !== 'string' || typeof input.profile_public !== 'boolean'
      || typeof input.portfolio_public !== 'boolean'
    ) throw new Error('profile settings');
    return checkedSettings(await researchRequest<ProfileSettings>('/api/community/profile/me', {
      method: 'PUT', retryOnRateLimit: false,
      body: jsonBody({
        bio: input.bio, profile_public: input.profile_public,
        portfolio_public: input.profile_public && input.portfolio_public,
      }),
    }));
  });
}

export async function getInvestorProfile(
  username: string,
): Promise<InvestorProfile | null> {
  const result = await run(() => researchRequest<InvestorProfile>(
    profilePath(username), { fast: true, retryOnTimeout: false }));
  return result.ok ? result.data : null;
}

export async function getDiscoverProfiles() {
  return run(async () => {
    const data = await researchRequest<{ profiles: ProfileSummary[] }>(
      '/api/community/profiles', { fast: true, retryOnTimeout: false });
    if (!Array.isArray(data?.profiles)) throw new Error('profiles');
    return data.profiles;
  });
}

export async function getFollowingProfiles() {
  return run(async () => {
    const data = await researchRequest<{ profiles: ProfileSummary[] }>(
      '/api/community/profiles/following', { fast: true, retryOnTimeout: false });
    if (!Array.isArray(data?.profiles)) throw new Error('profiles');
    return data.profiles;
  });
}

export async function followInvestor(username: string) {
  return run(() => researchRequest<{ followed: boolean; author?: string }>(
    `${profilePath(username)}/follow`, { method: 'POST', retryOnRateLimit: false }));
}

export async function unfollowInvestor(username: string) {
  return run(() => researchRequest<{ followed: boolean }>(
    `${profilePath(username)}/follow`, { method: 'DELETE' }));
}

/** Copia símbolos a tu watchlist y devuelve los pesos objetivo. Sin órdenes. */
export async function copyInvestorPortfolio(username: string) {
  return run(() => researchRequest<CopyPortfolioResult>(
    `${profilePath(username)}/copy-portfolio`,
    { method: 'POST', retryOnRateLimit: false }));
}
