'use client';

import { useEffect, useState, useSyncExternalStore } from 'react';
import { Eye, EyeOff } from 'lucide-react';
import { useT } from '@/lib/i18n/client';
import { applyPrivacyMode, initPrivacyMode, isPrivacyModeOn } from '@/lib/privacy-mode';

const noSubscribe = () => () => {};

/**
 * Modo privacidad en Ajustes > Perfil (antes en el menú de usuario;
 * orden 2026-12-19: los controles que cambian la app viven solo en
 * Ajustes). Oculta los importes marcados en este navegador para
 * compartir pantalla; el shell lo reaplica al montar (PrivacyModeSync).
 */
export default function PrivacyModeForm() {
    const t = useT();
    const stored = useSyncExternalStore(noSubscribe, isPrivacyModeOn, () => false);
    const [override, setOverride] = useState<boolean | null>(null);
    const privacyMode = override ?? stored;
    useEffect(() => { initPrivacyMode(); }, []);
    return (
        <button
            type="button"
            role="switch"
            aria-checked={privacyMode}
            onClick={() => {
                const next = !privacyMode;
                setOverride(next);
                applyPrivacyMode(next);
            }}
            className="inline-flex min-h-11 items-center gap-2 rounded-lg border border-theme-separator/60 px-3 text-base text-ink-heading transition-colors hover:border-chrome-level-border/60 hover:text-chrome-level"
        >
            {privacyMode
                ? <EyeOff aria-hidden="true" className="h-4 w-4" />
                : <Eye aria-hidden="true" className="h-4 w-4" />}
            {t(privacyMode ? 'settings.privacyMode.on' : 'settings.privacyMode.off')}
        </button>
    );
}
