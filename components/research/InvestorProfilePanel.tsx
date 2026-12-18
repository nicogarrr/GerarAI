'use client';

import Link from 'next/link';
import { useCallback, useEffect, useRef, useState } from 'react';

import {
  copyInvestorPortfolio, followInvestor, getDiscoverProfiles,
  getFollowingProfiles, getMyProfileSettings, unfollowInvestor,
  updateMyProfileSettings, type ProfileSummary,
} from '@/lib/actions/investor-profile.actions';
import { useFormat, useT } from '@/lib/i18n/client';
import { useThesisMutation } from './useThesisMutation';
import { investorProfileHref } from '@/lib/research/investor-profile-href';
import { isCommunityDemoAuthor } from '@/lib/research/community-demo';
import { InfoTip } from '@/components/ui/info-tip';

const input = 'min-h-11 w-full rounded-lg border border-theme-separator appearance-light:border-input bg-surface-0 px-3 text-base text-ink-heading placeholder:text-ink-secondary focus-visible:ring-2 focus-visible:ring-nav-active';
const primary = 'inline-flex min-h-11 items-center justify-center rounded-lg bg-action-strong px-4 text-sm font-medium text-white hover:bg-action-strong-hover disabled:opacity-50';
const ghost = 'inline-flex min-h-11 items-center rounded-lg border border-theme-separator px-3 text-sm font-medium text-ink-heading hover:border-accent-border/40 hover:text-chrome-level disabled:opacity-50';

type Failure = { status?: number; message?: string };

function failureText(t: ReturnType<typeof useT>, result: Failure) {
  return result.status === 401
    ? t('ui.thesisCommunity.signIn')
    : result.message || t('research.investorProfile.unavailable');
}

/** Ajustes opt-in del perfil inversor: ambos interruptores nacen apagados. */
export function InvestorProfileSettings() {
  const t = useT();
  const [username, setUsername] = useState<string | null>(null);
  const [bio, setBio] = useState('');
  const [profilePublic, setProfilePublic] = useState(false);
  const [portfolioPublic, setPortfolioPublic] = useState(false);
  const [load, setLoad] = useState<'loading' | 'ready' | Failure>('loading');
  const [attempt, setAttempt] = useState(0);
  const { pending: busy, error, setError, run } = useThesisMutation();
  const [notice, setNotice] = useState<string | null>(null);

  useEffect(() => {
    let current = true;
    void getMyProfileSettings().then((result) => {
      if (!current) return;
      if (!result.ok) {
        setLoad(result);
        return;
      }
      setUsername(result.data.username);
      setBio(result.data.bio);
      setProfilePublic(result.data.profile_public);
      setPortfolioPublic(result.data.profile_public && result.data.portfolio_public);
      setLoad('ready');
    }).catch(() => {
      if (current) setLoad({});
    });
    return () => { current = false; };
  }, [attempt]);

  const save = () => run(async () => {
    setNotice(null);
    const result = await updateMyProfileSettings({
      bio: bio.trim(), profile_public: profilePublic,
      portfolio_public: profilePublic && portfolioPublic,
    });
    if (!result.ok) {
      setError(failureText(t, result));
      return;
    }
    setBio(result.data.bio);
    setProfilePublic(result.data.profile_public);
    setPortfolioPublic(result.data.profile_public && result.data.portfolio_public);
    setNotice(t('research.investorProfile.saved'));
  });

  if (load === 'loading') {
    return <p className="text-sm text-ink-secondary" role="status">{t('common.states.loading')}</p>;
  }
  if (load !== 'ready') {
    return (
      <div className="flex flex-wrap items-center gap-2">
        <p className="text-sm text-chrome-ink" role="alert">{failureText(t, load)}</p>
        <button type="button" className={ghost} onClick={() => {
          setLoad('loading');
          setAttempt((value) => value + 1);
        }}>
          {t('common.actions.retry')}
        </button>
      </div>
    );
  }
  if (!username) {
    return (
      <p className="text-sm text-ink-secondary">
        {t('research.investorProfile.usernameNeeded')}
      </p>
    );
  }
  return (
    <form
      className="space-y-3"
      onChange={() => { setNotice(null); setError(null); }}
      onSubmit={(event) => { event.preventDefault(); void save(); }}
    >
      <label className="block text-sm text-chrome-ink">
        {t('research.investorProfile.bioLabel')}
        <textarea
          className={`${input} py-2`} value={bio} maxLength={280} readOnly={busy} rows={2}
          onChange={(event) => setBio(event.target.value)}
        />
        {bio.length >= 240 && (
          <span className="mt-1 block text-sm tabular-nums text-ink-secondary">{bio.length}/280</span>
        )}
      </label>
      <label className="flex min-h-11 items-center gap-2 text-sm text-chrome-ink">
        <input
          type="checkbox" checked={profilePublic} disabled={busy}
          onChange={(event) => {
            setProfilePublic(event.target.checked);
            // Cerrar el perfil cierra también la cartera: sin opt-in
            // latente que exponga los pesos al reabrirlo después.
            if (!event.target.checked) setPortfolioPublic(false);
          }}
        />
        {t('research.investorProfile.profilePublic')}
      </label>
      <label className="flex min-h-11 items-center gap-2 text-sm text-chrome-ink">
        <input
          type="checkbox" checked={portfolioPublic} disabled={busy || !profilePublic}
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
      {error ? <p role="alert" className="text-sm text-feedback-error-ink">{error}</p> : null}
      <p role="status" className="text-sm text-accent-ink empty:hidden">{notice}</p>
    </form>
  );
}

function ProfileRow({ profile, onToggle, busy }: {
  profile: ProfileSummary;
  busy: boolean;
  onToggle: (profile: ProfileSummary) => void;
}) {
  const t = useT();
  const f = useFormat();
  return (
    <li className="flex flex-wrap items-center gap-x-4 gap-y-1 rounded-xl border border-surface-2 appearance-light:border-border bg-surface-1 px-4 py-2">
      <Link
        href={investorProfileHref(profile.username)} prefetch={false}
        className="inline-flex min-h-11 min-w-0 items-center font-semibold text-accent-ink hover:text-chrome-level [overflow-wrap:anywhere]"
      >
        @{profile.username}
      </Link>
      {isCommunityDemoAuthor(profile.username) && (
        <span
          className="inline-flex min-h-6 items-center rounded-full border border-accent-border/40 px-2 text-sm font-semibold uppercase tracking-wide text-accent-ink"
          data-testid="community-demo-badge"
        >
          {t('research.communityTheses.demoBadge')}
        </span>
      )}
      {profile.mine && (
        <span className="text-sm text-ink-secondary">
          {t('research.investorProfile.you')}
        </span>
      )}
      {profile.portfolio_public && (
        <span className="text-sm text-ink-secondary">
          {t('research.investorProfile.publicPortfolioBadge')}
        </span>
      )}
      {(profile.bio || profile.followers > 0) && (
        <span className="min-w-0 basis-full text-sm text-ink-secondary [overflow-wrap:anywhere] sm:flex-1">
          {profile.bio}
          {profile.bio && profile.followers > 0 ? ' · ' : ''}
          {profile.followers > 0
            ? t('research.investorProfile.followers', {
              count: f.formatNumber(profile.followers),
            })
            : null}
        </span>
      )}
      {!profile.mine && (
        <button type="button" className={ghost} disabled={busy} onClick={() => onToggle(profile)}>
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

  const generation = useRef<symbol | null>(null);
  const active = useRef(new Set<string>());
  const [pending, setPending] = useState<string[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [retrying, setRetrying] = useState(false);

  const refresh = useCallback(async () => {
    const id = Symbol();
    generation.current = id;
    const [available, followed] = await Promise.allSettled([
      getDiscoverProfiles(), getFollowingProfiles(),
    ]);
    if (generation.current !== id) return;
    setDiscover(available.status === 'fulfilled' && available.value.ok ? available.value.data : null);
    setFollowing(followed.status === 'fulfilled' && followed.value.ok ? followed.value.data : null);
  }, []);

  useEffect(() => {
    void refresh();
    return () => { generation.current = null; };
  }, [refresh]);

  async function toggle(profile: ProfileSummary) {
    // Bloqueo por alias: un segundo toque no repite la mutación.
    const { username } = profile;
    if (active.current.has(username)) return;
    active.current.add(username);
    setPending([...active.current]);
    setError(null);
    try {
      const result = profile.following
        ? await unfollowInvestor(username)
        : await followInvestor(username);
      if (result.ok) await refresh();
      else setError(failureText(t, result));
    } catch {
      setError(t('research.investorProfile.unavailable'));
    } finally {
      active.current.delete(username);
      setPending([...active.current]);
    }
  }

  // Descubrir no repite a quien ya sigues (va en Seguidos, justo debajo)
  // ni tu propio perfil: la misma fila con el mismo botón dos veces en
  // la misma pantalla era el duplicado. Si Seguidos no cargó, no se
  // filtra por seguimiento: sin esa lectura no se esconde a nadie.
  const followedNames = Array.isArray(following)
    ? new Set(following.map((profile) => profile.username)) : null;
  const discoverRows = Array.isArray(discover)
    ? discover.filter((profile) => !profile.mine && !followedNames?.has(profile.username))
    : discover;

  if (discover === undefined && following === undefined) {
    return (
      <section aria-labelledby="investor-discover-title" data-testid="investor-discover-loading">
        <h2 id="investor-discover-title" className="text-base font-semibold text-ink-heading">
          {t('research.investorProfile.discoverTitle')}
        </h2>
        <p className="mt-2 text-sm text-ink-secondary" role="status">{t('common.states.loading')}</p>
      </section>
    );
  }
  return (
    <section aria-labelledby="investor-discover-title" className="space-y-4">
      <div>
        <h2 id="investor-discover-title" className="text-base font-semibold text-ink-heading">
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
          {/* Con Descubrir vacío de verdad, la línea de vacío ya dice
              que nace privado: repetirlo aquí era el mismo aviso dos
              veces seguidas. */}
          {!(Array.isArray(discover) && discover.length === 0) && (
            <p className="min-w-0 flex-1 text-sm text-ink-secondary">
              {t('research.investorProfile.shareNote')}
            </p>
          )}
        </div>
        {error ? <p role="alert" className="mt-2 text-sm text-feedback-error-ink">{error}</p> : null}
        {discover === null || following === null ? (
          <button type="button" className={ghost} disabled={retrying} onClick={() => {
            setRetrying(true);
            void refresh().finally(() => setRetrying(false));
          }}>
            {t('common.actions.retry')}
          </button>
        ) : null}
        {discoverRows === null ? (
          <p className="mt-2 text-sm text-ink-secondary" role="status">
            {t('research.investorProfile.unavailable')}
          </p>
        ) : discoverRows === undefined ? (
          <p className="mt-2 text-sm text-ink-secondary" role="status">
            {t('common.states.loading')}
          </p>
        ) : discoverRows.length === 0 ? (
          // Vacío tras filtrar duplicados no es «nadie ha abierto su
          // perfil»: son los de Seguidos (debajo) o el tuyo. Solo el
          // vacío real se anuncia.
          Array.isArray(discover) && discover.length === 0 ? (
            <p className="mt-2 text-sm text-ink-secondary">
              {t('research.investorProfile.discoverEmpty')}
            </p>
          ) : null
        ) : (
          <ul className="mt-3 grid gap-3">
            {discoverRows.map((profile) => (
              <ProfileRow
                key={profile.username} profile={profile} busy={pending.includes(profile.username)}
                onToggle={(row) => void toggle(row)}
              />
            ))}
          </ul>
        )}
      </div>
      {/* Descubrir y Seguidos vacios a la vez: basta la linea de
          Descubrir; la subseccion Seguidos repetia el vacio. */}
      {Array.isArray(discoverRows) && discoverRows.length === 0
        && Array.isArray(following) && following.length === 0 ? null : (
      <div>
        <h3 className="text-sm font-semibold text-ink-heading">
          {t('research.investorProfile.followingTitle')}
        </h3>
        {following === null ? (
          <p className="mt-2 text-sm text-ink-secondary" role="status">
            {t('research.investorProfile.unavailable')}
          </p>
        ) : following === undefined || following.length === 0 ? (
          <p className="mt-2 text-sm text-ink-secondary">
            {following === undefined ? t('common.states.loading') : t('research.investorProfile.followingEmpty')}
          </p>
        ) : (
          <ul className="mt-2 grid gap-3">
            {following.map((profile) => (
              <ProfileRow
                key={profile.username} profile={profile} busy={pending.includes(profile.username)}
                onToggle={(row) => void toggle(row)}
              />
            ))}
          </ul>
        )}
      </div>
      )}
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
  const { pending: busy, error, setError, run } = useThesisMutation();
  const [notice, setNotice] = useState<string | null>(null);

  const toggleFollow = () => run(async () => {
    setNotice(null);
    const result = following
      ? await unfollowInvestor(username)
      : await followInvestor(username);
    if (result.ok) setFollowing(result.data.followed === true);
    else setError(failureText(t, result));
  });

  const copy = () => run(async () => {
    setNotice(null);
    const result = await copyInvestorPortfolio(username);
    if (!result.ok) {
      setError(failureText(t, result));
      return;
    }
    const copied = t('research.investorProfile.copied', {
      added: f.formatNumber(result.data.added),
      already: f.formatNumber(result.data.already),
    });
    setNotice(result.data.truncated
      ? `${copied} ${t('research.investorProfile.copiedTruncated', {
        shown: f.formatNumber(result.data.items.length),
        total: f.formatNumber(result.data.items_total ?? result.data.items.length),
        omitted: f.formatNumber(result.data.omitted ?? 0),
      })}`
      : copied);
  });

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
          <>
            <button
              type="button" className={ghost} disabled={busy}
              onClick={() => void copy()}
            >
              {t('research.investorProfile.copy')}
            </button>
            {/* Qué hace copiar (y que no envía órdenes), en la (i) junto
                al botón: en línea era un párrafo bajo cada perfil. */}
            <InfoTip label={t('research.investorProfile.copy')}>
              <p>{t('research.investorProfile.copyNote')}</p>
            </InfoTip>
          </>
        )}
      </div>
      {error ? <p role="alert" className="text-sm text-feedback-error-ink">{error}</p> : null}
      <p role="status" className="text-sm text-accent-ink empty:hidden">{notice}</p>
    </div>
  );
}
