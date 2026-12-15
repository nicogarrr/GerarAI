'use client';

import { downloadBlob } from '@/lib/download-blob';
import { useEffect, useRef, useState } from 'react';
import { useRouter } from 'next/navigation';
import { lazyToast as toast } from '@/lib/lazy-toast';
import { Download, ShieldAlert } from 'lucide-react';

import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { deleteAccount, exportAccountData } from '@/lib/actions/privacy.actions';
import { useLocale, useT } from '@/lib/i18n/client';
import { knownBackendMessageEn } from '@/lib/research/backend-error-en';

export default function PrivacySettings({ email, hasPassword = true }: { email: string; hasPassword?: boolean }) {
    const t = useT();
    const locale = useLocale();
    // Los avisos de la acción de servidor llegan en castellano; en inglés se traducen al mostrarlos.
    const shown = (text: string) => (locale === 'en' ? knownBackendMessageEn(text) ?? text : text);
    const router = useRouter();
    const [exporting, setExporting] = useState(false);
    const [deleting, setDeleting] = useState(false);
    // Sin JS aún no hay onSubmit: un submit nativo sería GET con las
    // credenciales en la URL. Botón deshabilitado hasta hidratar + method="post".
    const [hydrated, setHydrated] = useState(false);
    useEffect(() => { setHydrated(true); }, []);
    const [confirmation, setConfirmation] = useState('');
    const [password, setPassword] = useState('');
    const [understood, setUnderstood] = useState(false);
    // Los fallos se quedan en pantalla como alerta (un toast desaparece antes de poder leerlo y reintentar).
    const [exportError, setExportError] = useState<{ title: string; description: string } | null>(null);
    const [deleteError, setDeleteError] = useState<{ title: string; description: string } | null>(null);
    const deleteErrorRef = useRef<HTMLDivElement>(null);
    useEffect(() => { if (deleteError) deleteErrorRef.current?.focus(); }, [deleteError]);

    const handleExport = async () => {
        setExporting(true);
        setExportError(null);
        try {
            const result = await exportAccountData();
            const blob = new Blob([result.content], { type: result.contentType });
            downloadBlob(result.filename, blob);
            toast.success(t('security.privacy.exported'));
        } catch (error) {
            setExportError({
                title: t('security.privacy.exportFailed'),
                description: error instanceof Error ? shown(error.message) : t('security.privacy.tryAgain'),
            });
        } finally {
            setExporting(false);
        }
    };

    const handleDelete = async (event: React.FormEvent<HTMLFormElement>) => {
        event.preventDefault();
        if (!understood) {
            toast.error(t('security.privacy.confirmWarning'));
            return;
        }
        setDeleting(true);
        setDeleteError(null);
        try {
            const result = await deleteAccount({ confirmation, password });
            if (!result.success) {
                setDeleteError({ title: t('security.privacy.deleteFailed'), description: shown(result.message) });
                return;
            }
            toast.success(t('security.privacy.deleted'), { description: shown(result.message) });
            router.push('/sign-in');
            router.refresh();
        } catch {
            setDeleteError({ title: t('security.privacy.deleteFailed'), description: t('security.privacy.sessionUnavailable') });
        } finally {
            setDeleting(false);
        }
    };

    return (
        <div className="min-w-0 space-y-8">
            <section className="min-w-0 rounded-lg border border-gray-800 p-5">
                <h2 className="break-words text-xl font-semibold text-white">{t('security.privacy.exportTitle')}</h2>
                <p className="mt-1 text-sm text-gray-400">
                    {t('security.privacy.exportText')}
                </p>
                <Button
                    className="mt-4 w-full min-w-0 whitespace-normal text-left sm:w-auto"
                    disabled={exporting}
                    onClick={handleExport}
                    type="button"
                    variant="outline"
                >
                    <Download aria-hidden="true" />
                    {exporting ? t('security.privacy.exporting') : t('security.privacy.exportButton')}
                </Button>
                {exportError ? (
                    <div role="alert" className="mt-3 rounded-lg border border-red-900/60 bg-red-950/20 p-3 text-sm text-red-200">
                        <p className="font-medium">{exportError.title}</p>
                        <p className="mt-1">{exportError.description}</p>
                    </div>
                ) : null}
            </section>

            <section className="min-w-0 rounded-lg border border-red-900/60 bg-red-950/10 p-5">
                <div className="flex min-w-0 items-start gap-3">
                    <ShieldAlert aria-hidden="true" className="mt-0.5 h-5 w-5 shrink-0 text-red-300" />
                    <div className="min-w-0">
                        <h2 className="break-words text-xl font-semibold text-white">{t('security.privacy.deleteTitle')}</h2>
                        <p className="mt-1 text-sm text-gray-400">
                            {t('security.privacy.deleteText')}
                        </p>
                    </div>
                </div>

                <form className="mt-5 space-y-4" method="post" onSubmit={handleDelete} aria-label={t('security.privacy.deleteFormAria')}>
                    <div>
                        <Label className="block break-words leading-6" htmlFor="delete-confirmation">
                            {t('security.privacy.typeToConfirmBefore')} <span className="block font-mono text-gray-200 [overflow-wrap:anywhere]">{email}</span> {t('security.privacy.typeToConfirmAfter')}
                        </Label>
                        <Input
                            autoComplete="off"
                            className="mt-2 min-h-11"
                            id="delete-confirmation"
                            name="confirmation"
                            onChange={(event) => setConfirmation(event.target.value)}
                            required
                            type="email"
                            value={confirmation}
                        />
                    </div>
                    {!hasPassword ? (
                        <p className="text-sm leading-6 text-gray-300">{t('security.privacy.oauthDeleteNote')}</p>
                    ) : null}
                    {hasPassword ? (
                    <div>
                        <Label htmlFor="delete-password">{t('security.privacy.currentPassword')}</Label>
                        <Input
                            autoComplete="current-password"
                            className="mt-2 min-h-11"
                            id="delete-password"
                            name="password"
                            onChange={(event) => setPassword(event.target.value)}
                            required
                            type="password"
                            value={password}
                        />
                    </div>
                    ) : null}
                    <label className="flex min-h-11 cursor-pointer items-start gap-3 py-2 text-sm leading-6 text-gray-300" htmlFor="delete-understood">
                        <input
                            checked={understood}
                            className="mt-0.5 size-5 shrink-0 accent-red-500"
                            id="delete-understood"
                            onChange={(event) => setUnderstood(event.target.checked)}
                            type="checkbox"
                        />
                        {t('security.privacy.understood')}
                    </label>
                    {deleteError ? (
                        <div ref={deleteErrorRef} tabIndex={-1} role="alert" className="rounded-lg border border-red-900/60 bg-red-950/20 p-3 text-sm text-red-200 outline-none">
                            <p className="font-medium">{deleteError.title}</p>
                            <p className="mt-1">{deleteError.description}</p>
                        </div>
                    ) : null}
                    <Button
                        className="w-full min-w-0 whitespace-normal text-left sm:w-auto"
                        disabled={!hydrated || deleting || !understood || !confirmation || (hasPassword && !password)}
                        type="submit"
                        variant="destructive"
                    >
                        {deleting ? t('security.privacy.deleting') : t('security.privacy.deleteButton')}
                    </Button>
                </form>
            </section>
        </div>
    );
}
