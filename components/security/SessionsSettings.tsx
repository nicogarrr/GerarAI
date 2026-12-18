'use client';

import { useCallback, useEffect, useState } from 'react';
import { MonitorSmartphone } from 'lucide-react';

import { Button } from '@/components/ui/button';
import {
    listAccountSessions,
    revokeAccountSession,
    revokeOtherAccountSessions,
    type AccountSession,
    type SessionsResult,
} from '@/lib/actions/sessions.actions';
import { useLocale, useT } from '@/lib/i18n/client';

/** Resumen legible del user-agent sin inventar: navegador y sistema si constan. */
function deviceLabel(userAgent: string | null, unknown: string): string {
    if (!userAgent) return unknown;
    const browser = /Edg\//.test(userAgent) ? 'Edge'
        : /OPR\//.test(userAgent) ? 'Opera'
        : /Firefox\//.test(userAgent) ? 'Firefox'
        : /Chrome\//.test(userAgent) ? 'Chrome'
        : /Safari\//.test(userAgent) ? 'Safari'
        : null;
    const os = /iPhone|iPad/.test(userAgent) ? 'iOS'
        : /Android/.test(userAgent) ? 'Android'
        : /Windows/.test(userAgent) ? 'Windows'
        : /Mac OS X/.test(userAgent) ? 'macOS'
        : /Linux/.test(userAgent) ? 'Linux'
        : null;
    if (browser && os) return `${browser} · ${os}`;
    return browser ?? os ?? unknown;
}

export default function SessionsSettings() {
    const t = useT();
    const locale = useLocale();
    const [sessions, setSessions] = useState<AccountSession[] | null>(null);
    const [error, setError] = useState<string | null>(null);
    const [busy, setBusy] = useState<string | null>(null);
    const [refreshPending, setRefreshPending] = useState(false);
    const [loading, setLoading] = useState(false);

    const load = useCallback(async () => {
        setLoading(true);
        setError(null);
        try {
            const result = await listAccountSessions();
            if (result.success) {
                setSessions(result.sessions);
                setRefreshPending(false);
                return;
            }
        } catch {
            // Un fallo de transporte también debe salir del estado de carga.
        } finally {
            setLoading(false);
        }
        setError(t('security.sessions.failed'));
    }, [t]);

    useEffect(() => {
        // eslint-disable-next-line react-hooks/set-state-in-effect -- carga unica de sesiones al montar; la accion de servidor es la fuente.
        void load();
    }, [load]);

    const act = async (key: string, run: () => Promise<SessionsResult>) => {
        setBusy(key);
        setError(null);
        try {
            const result = await run();
            if (result.refreshPending) {
                // No dejar botones activos sobre una lista que ya no es fiable.
                setSessions(null);
                setRefreshPending(true);
                return;
            }
            if (result.sessions.length > 0 || result.success) setSessions(result.sessions);
            if (!result.success) setError(result.message);
        } catch {
            setError(t('security.sessions.failed'));
        } finally {
            setBusy(null);
        }
    };

    const fmt = (value: string | null) => value
        ? new Intl.DateTimeFormat(locale === 'en' ? 'en-GB' : 'es-ES', {
            dateStyle: 'medium', timeStyle: 'short',
        }).format(new Date(value))
        : '—';

    const others = (sessions ?? []).filter((s) => !s.current).length;

    return (
        <div className="min-w-0">
            {error ? (
                <div role="alert" className="mb-3 rounded-lg border border-red-900/60 bg-red-950/20 p-3 text-sm text-red-200">
                    {error}
                </div>
            ) : null}
            {refreshPending ? (
                <p role="status" className="mb-3 text-sm text-gray-300">{t('security.sessions.revokedRefreshPending')}</p>
            ) : null}
            {sessions === null && (error || refreshPending) ? (
                <Button className="mb-3 min-h-11" disabled={loading} onClick={() => void load()} type="button" variant="outline">
                    {t('common.actions.retry')}
                </Button>
            ) : null}
            {sessions === null && !error && (!refreshPending || loading) ? (
                <p className="text-sm text-gray-400">{t('security.sessions.loading')}</p>
            ) : null}
            {sessions !== null && sessions.length === 0 ? (
                <p className="text-sm text-gray-400">{t('security.sessions.empty')}</p>
            ) : null}
            <ul className="space-y-3">
                {(sessions ?? []).map((session) => (
                    <li
                        key={session.id}
                        className="flex min-w-0 flex-wrap items-center gap-3 rounded-lg border border-gray-800 p-4"
                    >
                        <MonitorSmartphone aria-hidden="true" className="h-5 w-5 shrink-0 text-gray-400" />
                        <div className="min-w-0 flex-1">
                            <p className="break-words text-sm font-medium text-gray-100">
                                {deviceLabel(session.userAgent, t('security.sessions.unknownDevice'))}
                                {session.current ? (
                                    <span className="ml-2 rounded-full border border-teal-800 bg-teal-950/40 px-2 py-0.5 text-xs text-teal-200">
                                        {t('security.sessions.current')}
                                    </span>
                                ) : null}
                            </p>
                            <p className="mt-1 break-words text-xs text-gray-400">
                                {t('security.sessions.lastActive')}: {fmt(session.updatedAt)}
                                {session.ipAddress ? ` · IP ${session.ipAddress}` : ''}
                                {session.expiresAt ? ` · ${t('security.sessions.expires')}: ${fmt(session.expiresAt)}` : ''}
                            </p>
                        </div>
                        {!session.current ? (
                            <Button
                                className="min-h-11"
                                disabled={busy !== null}
                                onClick={() => void act(session.id, () => revokeAccountSession(session.id))}
                                type="button"
                                variant="outline"
                            >
                                {busy === session.id ? t('security.sessions.revoking') : t('security.sessions.revoke')}
                            </Button>
                        ) : null}
                    </li>
                ))}
            </ul>
            {others > 0 ? (
                <Button
                    className="mt-4 min-h-11 w-full whitespace-normal text-left sm:w-auto"
                    disabled={busy !== null}
                    onClick={() => void act('others', revokeOtherAccountSessions)}
                    type="button"
                    variant="outline"
                >
                    {busy === 'others' ? t('security.sessions.revoking') : t('security.sessions.revokeOthers')}
                </Button>
            ) : null}
        </div>
    );
}
