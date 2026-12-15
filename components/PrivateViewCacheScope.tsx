'use client';

import { createContext, useContext, useEffect, useRef, useState, type ReactNode } from 'react';
import { createPrivateViewScope, purgeRetiredViewCaches, watchPrivateViewLogout, type PrivateViewScope } from '@/lib/auth/private-view-cache';

const CacheContext = createContext<PrivateViewScope | null>(null);
const CacheUserContext = createContext<string | null>(null);

export function usePrivateViewCache(): PrivateViewScope | null {
    return useContext(CacheContext);
}

/** Usuario dueño del alcance: las lecturas/escrituras lo exigen como guarda. */
export function usePrivateViewUserId(): string | null {
    return useContext(CacheUserContext);
}

// The layout keys this by authenticated user. Neither a new account nor a new
// mount can inherit the previous mount's snapshots.
export function PrivateViewCacheScope({ userId, children }: { userId: string; children: ReactNode }) {
    const [scope] = useState(() => createPrivateViewScope(userId));
    const [revoked, setRevoked] = useState(false);
    const lifecycle = useRef(0);
    useEffect(() => {
        const generation = ++lifecycle.current;
        purgeRetiredViewCaches();
        const check = () => { if (!scope.active()) setRevoked(true); };
        const unwatch = watchPrivateViewLogout(check);
        window.addEventListener('pageshow', check);
        const revokeIfUnmounted = () => { if (lifecycle.current === generation) scope.revoke(); };
        // Check events that landed after render and before this listener.
        queueMicrotask(check);
        return () => {
            unwatch();
            window.removeEventListener('pageshow', check);
            // React may immediately replay the effect in StrictMode. A true
            // unmount invalidates old callbacks even if a new account mounts.
            queueMicrotask(revokeIfUnmounted);
        };
    }, [scope]);
    if (revoked) return null;
    return (
        <CacheContext.Provider value={scope}>
            <CacheUserContext.Provider value={userId}>{children}</CacheUserContext.Provider>
        </CacheContext.Provider>
    );
}
