/**
 * Apertura del Cerebro desde otras pantallas.
 *
 * Dos caminos, mismo destino:
 *  - evento `gerarai:open-brain` (CustomEvent<OpenBrainDetail>) cuando el
 *    Cerebro ya está montado — lo escucha GlobalBrain;
 *  - handoff por sessionStorage cuando hay navegación de por medio (la
 *    página-redirect del antiguo /research/assistant): se escribe ANTES de
 *    navegar y GlobalBrain lo recoge ya montado, sin carrera de efectos.
 *
 * El detalle `{ ticker, question, review_id }` unifica la antigua guía de
 * investigación: con ticker el Cerebro pregunta al asistente de research
 * (solo lectura); con review_id la pregunta queda anclada a esa revisión.
 */
export const OPEN_BRAIN_PENDING_KEY = 'gerarai:open-brain:pending';

export type KnowledgeBrainContext = { scope: 'letters' | 'library'; authors?: string[]; documentId?: number; thesisVersionId?: number; documentTitle?: string; ticker?: string };

export type OpenBrainDetail = {
    knowledge?: KnowledgeBrainContext;
    ticker?: string;
    question?: string;
    /** Only the explicitly labeled send buttons opt in. Old links remain drafts. */
    send?: true;
    review_id?: number;
};

const READY_ATTR = 'data-brain-ready';
export const BRAIN_OWNER_ATTR = 'data-brain-owner';
export const BRAIN_PENDING_MAX_AGE_MS = 60_000;

function currentBrainOwner(): string | undefined {
    return document.querySelector(`[${BRAIN_OWNER_ATTR}]`)?.getAttribute(BRAIN_OWNER_ATTR) || undefined;
}

/** Store one short-lived opening in this tab, never a conversation. */
export function queueBrainOpen(detail: OpenBrainDetail | null, target?: string): void {
    if (typeof window === 'undefined') return;
    const owner = currentBrainOwner();
    if (!owner) return;
    try {
        window.sessionStorage.setItem(OPEN_BRAIN_PENDING_KEY, JSON.stringify({
            owner, source: window.location.pathname, target: target ?? window.location.pathname, at: Date.now(), detail,
        }));
    } catch { /* storage unavailable: the user can retry after navigation */ }
}

export function clearBrainOpen(): void {
    try { window.sessionStorage.removeItem(OPEN_BRAIN_PENDING_KEY); } catch { /* storage unavailable */ }
}

export function takeBrainOpen(owner: string, pathname: string): OpenBrainDetail | null | undefined {
    try {
        const raw = window.sessionStorage.getItem(OPEN_BRAIN_PENDING_KEY);
        if (raw === null) return undefined;
        let pending: { owner?: unknown; source?: unknown; target?: unknown; at?: unknown; detail?: unknown } | null = null;
        try { pending = JSON.parse(raw); } catch { /* discard malformed and old unscoped entries */ }
        const age = typeof pending?.at === 'number' ? Date.now() - pending.at : NaN;
        if (!pending || pending.owner !== owner || typeof pending.source !== 'string' || typeof pending.target !== 'string'
            || !Number.isFinite(age) || age < 0 || age > BRAIN_PENDING_MAX_AGE_MS) {
            window.sessionStorage.removeItem(OPEN_BRAIN_PENDING_KEY);
            return undefined;
        }
        // A redirect can hydrate while the shell still sees the source route.
        if (pathname !== pending.target && pathname === pending.source) return undefined;
        window.sessionStorage.removeItem(OPEN_BRAIN_PENDING_KEY);
        if (pathname !== pending.target) return undefined;
        return normalizeBrainOpen(pending.detail);
    } catch { return undefined; }
}

export function normalizeBrainOpen(value: unknown): OpenBrainDetail | null | undefined {
    if (value === null || value === undefined) return null;
    if (typeof value !== 'object' || Array.isArray(value)) return undefined;
    const detail = value as OpenBrainDetail;
    const { ticker, reviewId } = brainHandoffContext(detail);
    const knowledge = knowledgeHandoff(detail);
    const question = typeof detail.question === 'string' ? detail.question.slice(0, 2000) : undefined;
    return { ...(ticker ? { ticker } : {}), ...(reviewId ? { review_id: reviewId } : {}),
        ...(knowledge ? { knowledge } : {}), ...(question ? { question } : {}), ...(question?.trim() && detail.send === true ? { send: true as const } : {}) };
}

/** GlobalBrain marca el documento cuando ya escucha el evento. */
export function markBrainReady(ready: boolean): void {
    if (typeof document === 'undefined') return;
    if (ready) document.documentElement.setAttribute(READY_ATTR, '1');
    else document.documentElement.removeAttribute(READY_ATTR);
}

/**
 * Abre el Cerebro desde cualquier pantalla. Con el Cerebro ya montado va por
 * evento; si aún no (carga directa), deja el handoff en sessionStorage, que
 * GlobalBrain recoge al montar. Nunca los dos a la vez: no se abre dos veces.
 */
export function openBrain(detail?: OpenBrainDetail): void {
    if (typeof window === 'undefined') return;
    if (document.documentElement.hasAttribute(READY_ATTR)) {
        window.dispatchEvent(new CustomEvent<OpenBrainDetail>('gerarai:open-brain', { detail }));
        return;
    }
    queueBrainOpen(detail ?? null);
}

/** El contexto de una apertura nunca hereda ticker ni revisión de otra. */
export function brainHandoffContext(detail?: OpenBrainDetail | null): { ticker: string; reviewId: number | undefined } {
    const ticker = typeof detail?.ticker === 'string' && /^[A-Z0-9.\-]{1,20}$/i.test(detail.ticker) ? detail.ticker.toUpperCase() : '';
    const id = detail?.review_id;
    return {
        ticker,
        reviewId: ticker && typeof id === 'number' && Number.isSafeInteger(id) && id > 0 ? id : undefined,
    };
}

/** Runtime validation also applies to sessionStorage handoffs. */
export function knowledgeHandoff(detail?: OpenBrainDetail | null): KnowledgeBrainContext | null {
    const k = detail?.knowledge;
    if (!k || (k.scope !== 'letters' && k.scope !== 'library')) return null;
    const ticker = typeof k.ticker === 'string' && /^[A-Z0-9.\-]{1,20}$/i.test(k.ticker.trim()) ? k.ticker.trim().toUpperCase() : undefined;
    const pinned = Number.isSafeInteger(k.documentId) && k.documentId! > 0;
    return {
        scope: k.scope,
        ...(pinned ? { documentId: k.documentId } : {}),
        ...(pinned && Number.isSafeInteger(k.thesisVersionId) && k.thesisVersionId! > 0 ? { thesisVersionId: k.thesisVersionId } : {}),
        ...(typeof k.documentTitle === 'string' ? { documentTitle: k.documentTitle.slice(0, 240) } : {}),
        ...(ticker ? { ticker } : {}),
        authors: Array.isArray(k.authors) ? k.authors.filter((a): a is string => typeof a === 'string' && a.length <= 200).slice(0, 200) : [],
    };
}

/** Marcador oculto con el que una página de doctrina declara su contexto. */
export const BRAIN_LIBRARY_CONTEXT_ID = 'brain-library-context';

/** Lee (y sanea) el contexto de doctrina que deja una página en su marcador. */
export function readLibraryContext(marker: HTMLElement | null): KnowledgeBrainContext | null {
    if (!marker) return null;
    let authors: unknown = [];
    try { authors = JSON.parse(marker.dataset.authors ?? '[]'); } catch { /* sin filtro de autor */ }
    const id = Number(marker.dataset.documentId);
    const thesisVersionId = Number(marker.dataset.thesisVersionId);
    return knowledgeHandoff({ knowledge: {
        scope: marker.dataset.scope === 'letters' ? 'letters' : 'library',
        authors: Array.isArray(authors) ? authors : [],
        ...(Number.isSafeInteger(id) && id > 0 ? { documentId: id } : {}),
        ...(Number.isSafeInteger(thesisVersionId) && thesisVersionId > 0 ? { thesisVersionId } : {}),
        ...(marker.dataset.documentTitle ? { documentTitle: marker.dataset.documentTitle } : {}),
        ...(marker.dataset.ticker ? { ticker: marker.dataset.ticker } : {}),
    } });
}
