'use client';

import Link from 'next/link';
import { useEffect, useState } from 'react';

import {
  copyInvestorPortfolio, followInvestor, getDiscoverProfiles,
  getFollowingProfiles, getMyProfileSettings, unfollowInvestor,
  updateMyProfileSettings, type ProfileSummary,
} from '@/lib/actions/investor-profile.actions';
import { useFormat, useT } from '@/lib/i18n/client';

const input = 'min-h-11 w-full rounded-lg border border-gray-700 bg-surface-0 px-3 text-base text-gray-100 placeholder:text-gray-400 focus-visible:ring-2 focus-visible:ring-teal-400';
const primary = 'inline-flex min-h-11 items-center justify-center rounded-lg bg-teal-800 px-4 text-sm font-medium text-white hover:bg-teal-700 disabled:opacity-50';
const ghost = 'inline-flex min-h-11 items-center rounded-lg border border-gray-700 px-3 text-sm font-medium text-gray-100 hover:border-teal-500/40 hover:text-teal-200 disabled:opacity-50';

export const investorProfileHref = (username: string) =>
  `/comunidad/inversor/${encodeURIComponent(username)}`;

/** Ajustes opt-in del perfil inversor: ambos interruptores nacen apagados. */
export function InvestorProfileSettings() {
  const t = useT();
  const [username, setUsername] = useState<string | null>(null);
  const [bio, setBio] = useState('');
  const [profilePublic, setProfilePublic] = useState(false);
  const [portfolioPublic, setPortfolioPublic] = useState(false);
  const [loaded, setLoaded] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);

  useEffect(() => {
    void getMyProfileSettings().then((result) => {
      if (result.ok) {
        setUsername(result.data.username);
        setBio(result.data.bio);
        setProfilePublic(result.data.profile_public);
        setPortfolioPublic(result.data.portfolio_public);
      } else {
        setNotice(t('research.investorProfile.unavailable'));
      }
      setLoaded(true);
    });
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  async function save() {
    if (busy) return;
    setBusy(true);
    setNotice(null);
    const result = await updateMyProfileSettings({
      bio: bio.trim(), profile_public: profilePublic,
      portfolio_public: portfolioPublic,
    });
    setBusy(false);
    setNotice(result.ok
      ? t('research.investorProfile.saved')
      : t('research.investorProfile.unavailable'));
  }

  if (!loaded) return null;
  if (!username) {
    return (
      <p className="text-sm text-gray-400">
        {t('research.investorProfile.usernameNeeded')}
      </p>
    );
  }
  return (
    <form
      className="space-y-3"
      onSubmit={(event) => { event.preventDefault(); void save(); }}
    >
      <label className="block text-sm text-gray-300">
        {t('research.investorProfile.bioLabel')}
        <input
          className={input} value={bio} maxLength={280}
          onChange={(event) => setBio(event.target.value)}
        />
      </label>
      <label className="flex min-h-11 items-center gap-2 text-sm text-gray-300">
        <input
          type="checkbox" checked={profilePublic}
          onChange={(event) => {
            setProfilePublic(event.target.checked);
            // Cerrar el perfil cierra también la cartera: sin opt-in
            // latente que exponga los pesos al reabrirlo después.
            if (!event.target.checked) setPortfolioPublic(false);
          }}
        />
        {t('research.investorProfile.profilePublic')}
      </label>
      <label className="flex min-h-11 items-center gap-2 text-sm text-gray-300">
        <input
          type="checkbox" checked={portfolioPublic} disabled={!profilePublic}
          onChange={(event) => setPortfolioPublic(event.target.checked)}
        />
        {t('research.investorProfile.portfolioPublic')}
      </label>
      <div className="flex flex-wrap items-center gap-2">
        <button type="submit" className={primary} disabled={busy}>
          {t('research.investorProfile.save')}
        </button>
        {profilePublic && (
          <Link href={investorProfileHref(username)} prefetch={false} className={ghost}>
            {t('research.investorProfile.viewMine')}
          </Link>
        )}
      </div>
      <p role="status" className="text-sm text-teal-300 empty:hidden">{notice}</p>
    </form>
  );
}

function ProfileRow({ profile, onToggle }: {
  profile: ProfileSummary;
  onToggle: (profile: ProfileSummary) => void;
}) {
  const t = useT();
  const f = useFormat();
  return (
    <li className="flex flex-wrap items-center gap-x-4 gap-y-1 rounded-xl border border-gray-800 bg-surface-1 px-4 py-2">
      <Link
        href={investorProfileHref(profile.username)} prefetch={false}
        className="inline-flex min-h-11 min-w-0 items-center font-semibold text-teal-300 hover:text-teal-200 [overflow-wrap:anywhere]"
      >
        @{profile.username}
      </Link>
      {profile.mine && (
        <span className="text-sm text-gray-400">
          {t('research.investorProfile.you')}
        </span>
      )}
      {profile.portfolio_public && (
        <span className="text-sm text-gray-400">
          {t('research.investorProfile.publicPortfolioBadge')}
        </span>
      )}
      <span className="min-w-0 flex-1 text-sm text-gray-400 [overflow-wrap:anywhere]">
        {profile.bio}
        {profile.bio ? ' · ' : ''}
        {t('research.investorProfile.followers', {
          count: f.formatNumber(profile.followers),
        })}
      </span>
      {!profile.mine && (
        <button type="button" className={ghost} onClick={() => onToggle(profile)}>
          {profile.following
            ? t('research.investorProfile.unfollow')
            : t('research.investorProfile.follow')}
        </button>
      )}
    </li>
  );
}

/** Descubrir inversores con perfil abierto y los que ya sigues. */
export function InvestorDiscoverPanel() {
  const t = useT();
  // undefined = cargando, null = no disponible, [] = vacio de verdad.
  // Antes null servia para los tres: al cargar la seccion no existia y
  // un fallo se pintaba como «todavia nadie ha abierto su perfil».
  const [discover, setDiscover] = useState<ProfileSummary[] | null | undefined>(undefined);
  const [following, setFollowing] = useState<ProfileSummary[] | null | undefined>(undefined);

  async function refresh() {
    const [discoverResult, followingResult] = await Promise.all([
      getDiscoverProfiles(), getFollowingProfiles(),
    ]);
    setDiscover(discoverResult.ok ? discoverResult.data : null);
    setFollowing(followingResult.ok ? followingResult.data : null);
  }
  useEffect(() => { void refresh(); }, []); // eslint-disable-line react-hooks/exhaustive-deps

  async function toggle(profile: ProfileSummary) {
    const result = profile.following
      ? await unfollowInvestor(profile.username)
      : await followInvestor(profile.username);
    if (result.ok) void refresh();
  }

  if (discover === undefined && following === undefined) {
    return (
      <section aria-labelledby="investor-discover-title" data-testid="investor-discover-loading">
        <h2 id="investor-discover-title" className="text-base font-semibold text-gray-100">
          {t('research.investorProfile.discoverTitle')}
        </h2>
        <p className="mt-2 text-sm text-gray-400" role="status">{t('common.states.loading')}</p>
      </section>
    );
  }
  return (
    <section aria-labelledby="investor-discover-title" className="space-y-4">
      <div>
        <h2 id="investor-discover-title" className="text-base font-semibold text-gray-100">
          {t('research.investorProfile.discoverTitle')}
        </h2>
        {/* CTA de compartir: el interruptor vivia solo en Ajustes y desde
            Comunidad no habia forma de llegar a el. Nace privado; abrirlo
            solo expone simbolos y pesos, nunca importes. */}
        <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1">
          <Link
            href="/settings/perfil#perfil-inversor" prefetch={false}
            className={primary} data-testid="share-portfolio-cta"
          >
            {t('research.investorProfile.shareCta')}
          </Link>
          <p className="min-w-0 flex-1 text-sm text-gray-400">
            {t('research.investorProfile.shareNote')}
          </p>
        </div>
        {discover === null ? (
          <p className="mt-2 text-sm text-gray-400" role="status">
            {t('research.investorProfile.unavailable')}
          </p>
        ) : discover === undefined || discover.length === 0 ? (
          <p className="mt-2 text-sm text-gray-400">
            {discover === undefined ? t('common.states.loading') : t('research.investorProfile.discoverEmpty')}
          </p>
        ) : (
          <ul className="mt-3 grid gap-3">
            {discover.map((profile) => (
              <ProfileRow
                key={profile.username} profile={profile}
                onToggle={(row) => void toggle(row)}
              />
            ))}
          </ul>
        )}
      </div>
      <div>
        <h3 className="text-sm font-semibold text-gray-100">
          {t('research.investorProfile.followingTitle')}
        </h3>
        {following === null ? (
          <p className="mt-2 text-sm text-gray-400" role="status">
            {t('research.investorProfile.unavailable')}
          </p>
        ) : following === undefined || following.length === 0 ? (
          <p className="mt-2 text-sm text-gray-400">
            {following === undefined ? t('common.states.loading') : t('research.investorProfile.followingEmpty')}
          </p>
        ) : (
          <ul className="mt-2 grid gap-3">
            {following.map((profile) => (
              <ProfileRow
                key={profile.username} profile={profile}
                onToggle={(row) => void toggle(row)}
              />
            ))}
          </ul>
        )}
      </div>
    </section>
  );
}

/** Seguir/dejar de seguir y copiar la cartera pública, sin órdenes. */
export function InvestorProfileActions({ username, initialFollowing, canCopy }: {
  username: string;
  initialFollowing: boolean;
  canCopy: boolean;
}) {
  const t = useT();
  const f = useFormat();
  const [following, setFollowing] = useState(initialFollowing);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);

  async function toggleFollow() {
    if (busy) return;
    setBusy(true);
    const result = following
      ? await unfollowInvestor(username)
      : await followInvestor(username);
    setBusy(false);
    if (result.ok) setFollowing(!following);
    else setNotice(t('research.investorProfile.unavailable'));
  }

  async function copy() {
    if (busy) return;
    setBusy(true);
    setNotice(null);
    const result = await copyInvestorPortfolio(username);
    setBusy(false);
    setNotice(result.ok
      ? t('research.investorProfile.copied', {
        added: f.formatNumber(result.data.added),
        already: f.formatNumber(result.data.already),
      })
      : t('research.investorProfile.unavailable'));
  }

  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-2">
        <button
          type="button" className={primary} disabled={busy}
          onClick={() => void toggleFollow()}
        >
          {following
            ? t('research.investorProfile.unfollow')
            : t('research.investorProfile.follow')}
        </button>
        {canCopy && (
          <button
            type="button" className={ghost} disabled={busy}
            onClick={() => void copy()}
          >
            {t('research.investorProfile.copy')}
          </button>
        )}
      </div>
      {canCopy && (
        <p className="text-sm text-gray-400">
          {t('research.investorProfile.copyNote')}
        </p>
      )}
      <p role="status" className="text-sm text-teal-300 empty:hidden">{notice}</p>
    </div>
  );
}
