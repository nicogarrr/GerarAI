'use client';

import { useState, useSyncExternalStore } from 'react';
import { useT } from '@/lib/i18n/client';
import { readBrainChatModel, readBrainChatModelExpired, subscribeBrainChatModel, writeBrainChatModel } from '@/lib/brain/chat-model';

/** La promoción Hy4 ha terminado. Una preferencia antigua solo se retira
 * al elegirlo explícitamente; visitar Ajustes no cambia de proveedor. */
export default function BrainChatModelForm({
    serverModel = null, llmAvailable = true, canManage = true,
}: { serverModel?: string | null; llmAvailable?: boolean; canManage?: boolean }) {
    const t = useT();
    const legacy = useSyncExternalStore(subscribeBrainChatModel, readBrainChatModelExpired, () => false);
    const [resetFailed, setResetFailed] = useState(false);
    const reset = () => {
        try {
            const storage = window.localStorage;
            writeBrainChatModel(storage, '');
            setResetFailed(Boolean(readBrainChatModel(storage)));
            window.dispatchEvent(new Event('gerarai:chat-model'));
        } catch { setResetFailed(true); }
    };

    return (
        <div id="chat-model" className="flex flex-col gap-1 text-base text-chrome-ink">
            <h2 className="font-medium text-ink-heading">{t('settings.llm.chatModelLabel')}</h2>
            <p className="break-words">{serverModel
                ? t('settings.llm.chatModelServer', { model: serverModel })
                : t('settings.llm.chatModelDefault')}</p>
            {legacy ? (
                <div className="space-y-2">
                    <p role="status">{t('settings.llm.chatModelHy4')}</p>
                    {serverModel && llmAvailable ? (
                        <button type="button" className="min-h-11 rounded-md border border-chrome-search-border px-3 text-accent-ink" onClick={reset}>
                            {t('settings.llm.chatModelReset')}
                        </button>
                    ) : null}
                    {resetFailed ? <p role="alert">{t('settings.llm.chatModelResetFailed')}</p> : null}
                </div>
            ) : null}
            <p className="text-base leading-snug text-ink-secondary">
                {t('settings.llm.chatModelHint')}{' '}
                {!llmAvailable ? (
                    <span>{t('settings.llm.chatModelManageUnavailable')}</span>
                ) : canManage ? (
                    <a className="inline-flex min-h-11 items-center text-accent-ink underline underline-offset-4 hover:text-chrome-level" href="#llm" onClick={() => document.getElementById('llm-config')?.setAttribute('open', '')}>
                        {t('settings.llm.chatModelManage')}
                    </a>
                ) : null}
            </p>
        </div>
    );
}
