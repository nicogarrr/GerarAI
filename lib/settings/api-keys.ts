/** Tipos y scopes de la API pública v1 (espejo de app/services/public_api.py). */

export const API_KEY_SCOPES = [
    'research:read',
    'valuation:read',
    'thesis:read',
    'portfolio:read',
    'watchlist:read',
    'screener:read',
    'community:read',
] as const;

export type ApiKeyScope = (typeof API_KEY_SCOPES)[number];

/** Por defecto todo menos cartera: lo sensible se marca a propósito. */
export const DEFAULT_API_KEY_SCOPES: ApiKeyScope[] = API_KEY_SCOPES.filter(
    (scope) => scope !== 'portfolio:read' && scope !== 'community:read',
);

export type ApiKeyInfo = {
    id: number;
    name: string;
    prefix: string;
    scopes: string[];
    rate_limit_per_minute: number;
    created_at: string | null;
    last_used_at: string | null;
    expires_at: string | null;
    revoked_at: string | null;
    active: boolean;
};

export type ApiKeysList = {
    keys: ApiKeyInfo[];
    scopes: string[];
    max_active_keys: number;
};

export type CreatedApiKey = {
    key: ApiKeyInfo;
    /** Secreto en claro: solo viaja en la respuesta de creación. */
    secret: string;
    warning: string;
};
