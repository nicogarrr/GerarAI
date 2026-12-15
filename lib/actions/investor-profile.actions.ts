'use server';

import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { jsonBody, researchRequest } from '@/lib/research/client';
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
  portfolio: { items: PortfolioWeight[]; note: string } | null;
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

type Result<T> = { ok: true; data: T } | { ok: false };

async function run<T>(task: () => Promise<T>): Promise<Result<T>> {
  try {
    await requireAuthenticatedUser();
    return { ok: true, data: await task() };
  } catch {
    return { ok: false };
  }
}

const profilePath = (username: string) =>
  `/api/community/profiles/${encodeURIComponent(username.trim().toLowerCase())}`;

export async function getMyProfileSettings() {
  return run(() => researchRequest<ProfileSettings>('/api/community/profile/me', {
    fast: true, retryOnTimeout: false,
  }));
}

export async function updateMyProfileSettings(input: {
  bio: string;
  profile_public: boolean;
  portfolio_public: boolean;
}) {
  return run(() => researchRequest<ProfileSettings>('/api/community/profile/me', {
    method: 'PUT', body: jsonBody(input), retryOnRateLimit: false,
  }));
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
