'use client';

import { useEffect, useState } from 'react';
import { useRouter } from 'next/navigation';

import { useT } from '@/lib/i18n/client';
import { checkUsernameAvailability, updateUsername, type UsernameAvailability } from '@/lib/actions/username.actions';
import { USERNAME_MAX, validateUsernameForClaim } from '@/lib/auth/username-policy';

/**
 * Nombre de usuario público (fase 3): se ve en los comentarios y enlaza tus
 * comentarios entre empresas. Solo la tesis exige posición. Se puede cambiar
 * cuando se quiera si el nuevo está libre (la acción de servidor cierra la
 * unicidad). También se usa en línea en Comunidad para no mandar a Ajustes.
 */
export default function UsernameForm({ initial, onSaved }: { initial: string | null; onSaved?: (username: string) => void }) {
  const t = useT();
  const router = useRouter();
  const [value, setValue] = useState(initial ?? '');
  const [current, setCurrent] = useState(initial);
  const [pending, setPending] = useState(false);
  const [message, setMessage] = useState<{ kind: 'ok' | 'error'; text: string } | null>(null);
  const [availabilityResult, setAvailabilityResult] = useState<{ for: string; state: UsernameAvailability } | null>(null);

  // «Guardar» deshabilitado, explicado: vacío o
  // igual al actual. Sin este texto el botón parecía roto.
  const trimmed = value.trim();
  const isUnchanged = trimmed.length > 0 && trimmed.toLowerCase() === (current ?? '').toLowerCase();

  // Disponibilidad en vivo (solo lectura, no asigna): saber si está libre
  // antes de guardar, no por el error al guardar.
  const availabilityCheckable = Boolean(trimmed) && !isUnchanged && validateUsernameForClaim(trimmed).ok
    && typeof checkUsernameAvailability === 'function';
  const availability: UsernameAvailability | 'checking' | null = !availabilityCheckable
    ? null
    : availabilityResult?.for === trimmed ? availabilityResult.state : 'checking';
  useEffect(() => {
    if (!availabilityCheckable) return;
    let active = true;
    const timer = setTimeout(() => {
      checkUsernameAvailability(trimmed)
        .then((result) => { if (active) setAvailabilityResult({ for: trimmed, state: result }); })
        .catch(() => { if (active) setAvailabilityResult({ for: trimmed, state: 'unavailable' }); });
    }, 400);
    return () => { active = false; clearTimeout(timer); };
  }, [trimmed, availabilityCheckable]);
  const saveDisabled = pending || trimmed.length === 0 || isUnchanged || availability === 'taken';
  const saveHint = pending
    ? null
    : trimmed.length === 0
      ? t('settings.username.emptyHint')
      : isUnchanged
        ? t('settings.username.unchangedHint')
        : null;

  const submit = async () => {
    if (pending) return;
    const check = validateUsernameForClaim(value);
    if (!check.ok) {
      setMessage({ kind: 'error', text: t('auth.endpointErrors.usernameInvalid') });
      return;
    }
    setPending(true);
    setMessage(null);
    const result = await updateUsername(value).catch(() => ({
      ok: false as const, message: t('auth.endpointErrors.unavailable'),
    }));
    if (result.ok) {
      setCurrent(result.username);
      onSaved?.(result.username);
      // La identidad y los permisos de publicar (Comunidad, listas,
      // perfil) se renderizan en servidor con el username de la sesión:
      // sin refresh, quien acababa de elegir nombre seguía bloqueado
      // hasta recargar a mano.
      router.refresh();
      setValue(result.username);
      setMessage({ kind: 'ok', text: t('settings.username.saved') });
    } else {
      setMessage({ kind: 'error', text: result.message });
    }
    setPending(false);
  };

  return (
    <div data-testid="username-form">
      {current ? (
        <p className="text-base leading-6 text-chrome-ink" data-testid="username-current">
          {t('settings.username.current', { username: current })}
        </p>
      ) : !onSaved && (
        <p className="text-base leading-6 text-foreground" data-testid="username-missing">{t('settings.username.missing')}</p>
      )}
      <div className="mt-3 flex flex-wrap items-start gap-3">
        <div className="min-w-0 flex-1">
          <label htmlFor="username-input" className="sr-only">{t('auth.signUp.usernameLabel')}</label>
          <input
            id="username-input"
            value={value}
            maxLength={USERNAME_MAX}
            autoComplete="username"
            onChange={(event) => setValue(event.target.value)}
            onKeyDown={(event) => { if (event.key === 'Enter') { event.preventDefault(); if (!saveDisabled) void submit(); } }}
            // Placeholder neutro: el de registro
            // («inversor_2026») parecía un nombre ya guardado mientras el
            // texto decía «Aún no tienes nombre». En Ajustes el placeholder
            // nunca es un ejemplo con pinta de valor real.
            placeholder={t('settings.username.placeholder')}
            className="min-h-12 w-full rounded-lg border border-choice-border bg-transparent px-3 py-2.5 text-base text-ink-heading placeholder:text-muted-foreground focus-visible:border-nav-active focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          />
        </div>
        <button
          type="button"
          disabled={saveDisabled}
          onClick={submit}
          aria-describedby={saveHint ? 'username-save-hint' : undefined}
          className="flex min-h-12 items-center rounded-lg bg-action-strong px-4 text-base font-medium text-white hover:bg-action-strong-hover disabled:opacity-50"
          data-testid="username-save"
        >
          {t('settings.username.save')}
        </button>
      </div>
      {saveHint ? <p id="username-save-hint" className="mt-2 text-base leading-6 text-foreground">{saveHint}</p> : null}
      {availability && availability !== 'current' ? (
        <p role="status" data-testid="username-availability" className={`mt-2 text-base leading-6 ${availability === 'taken' || availability === 'invalid' ? 'text-feedback-error-ink' : availability === 'free' ? 'text-accent-ink' : 'text-foreground'}`}>
          {t(availability === 'checking' ? 'settings.username.checking'
            : availability === 'free' ? 'settings.username.available'
            : availability === 'taken' ? 'settings.username.taken'
            : availability === 'invalid' ? 'settings.username.invalid'
            : 'settings.username.unavailable')}
        </p>
      ) : null}
      <p className="mt-2 text-base leading-6 text-foreground">{t('auth.signUp.usernameHint')}</p>
      {message ? (
        <p role={message.kind === 'error' ? 'alert' : 'status'} className={`mt-2 text-base leading-6 ${message.kind === 'error' ? 'text-feedback-error-ink' : 'text-accent-ink'}`} data-testid="username-message">
          {message.text}
        </p>
      ) : null}
    </div>
  );
}
