'use client';

import { useState } from 'react';
import { useT } from '@/lib/i18n/client';
import { readBrainChatModel, writeBrainChatModel, type BrainChatModel } from '@/lib/brain/chat-model';

/**
 * Preferencia "Modelo del chat general" del Cerebro (Ajustes > LLM).
 * Local del navegador: el panel la lee al abrirse (lib/brain/chat-model).
 * `llmAvailable` dice si la sección de proveedor y modelo cargó: sin ella el
 * enlace «Configurar proveedor y modelo» era un callejón sin salida (ancla
 * #llm sin destino) y se muestra el motivo en vez del enlace.
 */
export default function BrainChatModelForm({ serverModel = null, llmAvailable = true }: { serverModel?: string | null; llmAvailable?: boolean }) {
    const t = useT();
    const [model, setModel] = useState<BrainChatModel>(() => readBrainChatModel(globalThis.localStorage));
    const choose = (value: string) => {
        const next: BrainChatModel = value === 'hy4-flash-free' ? 'hy4-flash-free' : '';
        setModel(next);
        writeBrainChatModel(globalThis.localStorage, next);
    };
    return (
        <div className="flex flex-col gap-1 text-sm text-gray-300">
            <label className="flex flex-col gap-1">
                {t('settings.llm.chatModelLabel')}
                <select
                    aria-label={t('settings.llm.chatModelLabel')}
                    value={model}
                    onChange={(e) => choose(e.target.value)}
                    className="min-h-11 w-64 max-w-full rounded border border-gray-700 bg-gray-950 px-3 text-base sm:text-sm text-gray-200"
                >
                    <option value="">{serverModel ? t('settings.llm.chatModelServer', { model: serverModel }) : t('settings.llm.chatModelDefault')}</option>
                    <option value="hy4-flash-free">{t('settings.llm.chatModelHy4')}</option>
                </select>
            </label>
            <p className="max-w-md text-xs leading-5 text-gray-500">
                {t('settings.llm.chatModelHint')}{' '}
                {llmAvailable ? (
                    <a className="inline-flex min-h-11 items-center text-teal-300 underline underline-offset-4 hover:text-teal-200" href="#llm">
                        {t('settings.llm.chatModelManage')}
                    </a>
                ) : (
                    <span>{t('settings.llm.chatModelManageUnavailable')}</span>
                )}
            </p>
        </div>
    );
}
