'use client';

import { useState, useSyncExternalStore } from 'react';
import { useT } from '@/lib/i18n/client';
import { readBrainChatModel, writeBrainChatModel } from '@/lib/brain/chat-model';

function subscribe(onChange: () => void) {
    window.addEventListener('storage', onChange);
    window.addEventListener('gerarai:chat-model', onChange);
    return () => {
        window.removeEventListener('storage', onChange);
        window.removeEventListener('gerarai:chat-model', onChange);
    };
}

function hasLegacySelection() {
    try { return Boolean(readBrainChatModel(window.localStorage)); }
    catch { return false; }
}

/** La promoción Hy4 ha terminado. Una preferencia antigua solo se retira
 * al elegirlo explícitamente; visitar Ajustes no cambia de proveedor. */
export default function BrainChatModelForm({
    serverModel = null, llmAvailable = true, canManage = true,
}: { serverModel?: string | null; llmAvailable?: boolean; canManage?: boolean }) {
    const t = useT();
    const legacy = useSyncExternalStore(subscribe, hasLegacySelection, () => false);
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
        <div id="chat-model" className="flex flex-col gap-1 text-sm text-gray-300">
            <h2 className="font-medium text-gray-100">{t('settings.llm.chatModelLabel')}</h2>
            <p className="break-words">{serverModel
                ? t('settings.llm.chatModelServer', { model: serverModel })
                : t('settings.llm.chatModelDefault')}</p>
            {legacy ? (
                <div className="space-y-2">
                    <p role="status">{t('settings.llm.chatModelHy4')}</p>
                    {serverModel && llmAvailable ? (
                        <button type="button" className="min-h-11 rounded-md border border-gray-600 px-3 text-teal-300" onClick={reset}>
                            {t('settings.llm.chatModelReset')}
                        </button>
                    ) : null}
                    {resetFailed ? <p role="alert">{t('settings.llm.chatModelResetFailed')}</p> : null}
                </div>
            ) : null}
            <p className="max-w-md text-xs leading-5 text-gray-400">
                {t('settings.llm.chatModelHint')}{' '}
                {!llmAvailable ? (
                    <span>{t('settings.llm.chatModelManageUnavailable')}</span>
                ) : canManage ? (
                    <a className="inline-flex min-h-11 items-center text-teal-300 underline underline-offset-4 hover:text-teal-200" href="#llm">
                        {t('settings.llm.chatModelManage')}
                    </a>
                ) : null}
            </p>
        </div>
    );
}
