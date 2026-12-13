'use client';

import { useState } from 'react';

import { useT } from '@/lib/i18n/client';
import { updateUsername } from '@/lib/actions/username.actions';
import { USERNAME_MAX, validateUsername } from '@/lib/auth/username-policy';

/**
 * Nombre de usuario público (fase 3): se ve en los comentarios y enlaza tus
 * comentarios entre empresas. Solo la tesis exige posición. Un cambio cada 30
 * días (lo impone la acción de servidor, que también cierra la unicidad).
 */
export default function UsernameForm({ initial, onSaved }: { initial: string | null; onSaved?: (username: string) => void }) {
  const t = useT();
  const [value, setValue] = useState(initial ?? '');
  const [current, setCurrent] = useState(initial);
  const [pending, setPending] = useState(false);
  const [message, setMessage] = useState<{ kind: 'ok' | 'error'; text: string } | null>(null);

  // «Guardar» deshabilitado, explicado: vacío o
  // igual al actual. Sin este texto el botón parecía roto.
  const trimmed = value.trim();
  const isUnchanged = trimmed.length > 0 && trimmed.toLowerCase() === (current ?? '').toLowerCase();
  const saveDisabled = pending || trimmed.length === 0 || isUnchanged;
  const saveHint = pending
    ? null
    : trimmed.length === 0
      ? t('settings.username.emptyHint')
      : isUnchanged
        ? t('settings.username.unchangedHint')
        : null;

  const submit = async () => {
    if (pending) return;
    const check = validateUsername(value);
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
        <p className="text-sm text-gray-300" data-testid="username-current">
          {t('settings.username.current', { username: current })}
        </p>
      ) : !onSaved && (
        <p className="text-sm text-gray-400" data-testid="username-missing">{t('settings.username.missing')}</p>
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
            // Placeholder neutro: el de registro
            // («inversor_2026») parecía un nombre ya guardado mientras el
            // texto decía «Aún no tienes nombre». En Ajustes el placeholder
            // nunca es un ejemplo con pinta de valor real.
            placeholder={t('settings.username.placeholder')}
            className="w-full rounded-lg border border-gray-700 bg-transparent px-3 py-2.5 text-base text-gray-100 placeholder:text-gray-500 focus-visible:border-teal-400 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring sm:text-sm"
          />
        </div>
        <button
          type="button"
          disabled={saveDisabled}
          onClick={submit}
          aria-describedby={saveHint ? 'username-save-hint' : undefined}
          className="flex min-h-11 items-center rounded-lg bg-teal-800 px-4 text-sm font-medium text-white hover:bg-teal-700 disabled:opacity-50"
          data-testid="username-save"
        >
          {t('settings.username.save')}
        </button>
      </div>
      {saveHint ? <p id="username-save-hint" className="mt-2 text-xs text-gray-400">{saveHint}</p> : null}
      <p className="mt-1 text-xs leading-5 text-gray-500">{t('auth.signUp.usernameHint')}</p>
      {message ? (
        <p role={message.kind === 'error' ? 'alert' : 'status'} className={`mt-2 text-sm ${message.kind === 'error' ? 'text-red-300' : 'text-teal-300'}`} data-testid="username-message">
          {message.text}
        </p>
      ) : null}
    </div>
  );
}
