'use client';

import dynamic from 'next/dynamic';
import { Suspense, useCallback, useEffect, useRef, useState } from 'react';
import { useT } from '@/lib/i18n/client';
import { usePathname } from 'next/navigation';
import { brainStorageKey, restoreConversation, serializeConversation, type StoredBrainMessage } from '@/lib/brain/conversation';
import { BRAIN_LIBRARY_CONTEXT_ID, markBrainReady, normalizeBrainOpen, takeBrainOpen, clearBrainOpen, type OpenBrainDetail, knowledgeHandoff, readLibraryContext, type KnowledgeBrainContext } from '@/lib/brain/open-brain';
import { peekSignupIntent, takeSignupIntent } from '@/lib/auth/signup-intent';
import type { BrainMessage } from './GlobalBrainPanel';
import { isHistoryTurn } from '@/lib/brain/history';
import type { AiAvailabilityBlocks } from '@/components/ai/AiAvailabilityNotice';

// El panel del cerebro (chat, guía, biblioteca: ~16 KB gz con sus dependencias)
// solo hace falta al abrirlo. Importado estático viajaba en el layout
// autenticado, es decir, en la carga inicial de TODAS las páginas, aunque el
// panel esté cerrado. El gatillo queda eager aquí; el panel carga diferido y
// se precarga al rozar el gatillo (pointerdown/focus) o al llegar una apertura
// por evento/handoff.
const loadBrainPanel = () => import('./GlobalBrainPanel');
function BrainPanelLoading({ tourActive = false, onClose }: { tourActive?: boolean; onClose?: () => void }) {
    const t = useT();
    // Cerrable siempre: si el chunk tarda o falla, este marcador no puede
    // quedarse tapando la pantalla sin salida (en móvil no hay Escape). El
    // fallback de dynamic() no recibe props, así que sin onClose se cierra
    // por el mismo evento que ya escucha el shell.
    const close = onClose ?? (() => window.dispatchEvent(new Event('gerarai:end-brain-preview')));
    return (
        <div
            data-testid="brain-panel-loading"
            className={`fixed z-40 left-[calc(0.5rem+env(safe-area-inset-left))] right-[calc(0.5rem+env(safe-area-inset-right))] top-[calc(var(--shell-top)+0.5rem)] rounded-lg border border-indigo-500/30 bg-surface-1 p-4 md:left-auto md:top-0 md:bottom-0 md:right-0 md:h-dvh md:rounded-none md:pr-[env(safe-area-inset-right)] ${tourActive ? 'bottom-[calc(17.5rem+env(safe-area-inset-bottom))] md:w-[min(380px,calc(100vw-2rem))]' : 'bottom-[calc(5rem+env(safe-area-inset-bottom))] md:w-[min(480px,calc(100vw-2rem))] lg:w-[min(560px,calc(100vw-2rem))]'}`}
        >
            <div className="flex items-start justify-between gap-2">
                <span role="status" aria-label={t('brain.loading')} className="mt-2 block h-4 w-1/2 animate-pulse rounded bg-slate-700" />
                <button
                    type="button"
                    onClick={close}
                    aria-label={t('brain.panel.closeAria')}
                    className="inline-flex min-h-11 min-w-11 shrink-0 items-center justify-center rounded-md text-xl leading-none text-slate-400 transition-colors hover:bg-slate-800 hover:text-white"
                >
                    <span aria-hidden="true">×</span>
                </button>
            </div>
        </div>
    );
}
const GlobalBrainPanel = dynamic(() => loadBrainPanel().then((mod) => mod.GlobalBrainPanel), {
    loading: () => <BrainPanelLoading />,
});


interface GlobalBrainProps {
    userId: string;
}

/**
 * Shell del cerebro global de GerarAI, montado UNA vez en el layout
 * autenticado: mantiene los oyentes de apertura (evento gerarai:open-brain,
 * handoff pendiente en
 * sessionStorage, marcador de contexto de la biblioteca) y el estado de la
 * conversación, para que cerrar y reabrir no la pierda aunque el panel se
 * desmonte. El panel pesado vive en GlobalBrainPanel (chunk diferido).
 */
export function GlobalBrain({ userId }: GlobalBrainProps) {
    // El panel, su historial en memoria y los bloqueos de #7814 pertenecen
    // a una sola identidad; desmontar invalida también las respuestas tardías.
    return <UserBrain key={userId} userId={userId} />;
}

function UserBrain({ userId }: GlobalBrainProps) {
    const t = useT();
    const pathname = usePathname();
    const [isOpen, setIsOpen] = useState(false);
    const [availabilityBlocks] = useState<AiAvailabilityBlocks>(() => new Map());
    // Sin botón flotante: el cerebro rosa fijo abajo a la derecha tapaba
    // controles en casi todas las páginas (auditoría 2026-12-14). El acceso
    // vive en la cabecera en todos los anchos (HeaderBrainButton) y el
    // panel se abre por evento/handoff como hasta ahora.
    // Tour guiado en marcha: su tarjeta vive en la esquina inferior y el
    // panel debe dejarle sitio; GuidedTour marca
    // <body data-guided-tour="active">.
    const [knowledge, setKnowledge] = useState<KnowledgeBrainContext | null>(null);
    const [tourActive, setTourActive] = useState(false);

    useEffect(() => {
        const sync = () => setTourActive(document.body.dataset.guidedTour === 'active');
        sync();
        const observer = new MutationObserver(sync);
        observer.observe(document.body, { attributes: true, attributeFilter: ['data-guided-tour'] });
        return () => observer.disconnect();
    }, []);

    // La conversación se conserva al navegar y al cerrar el panel: se restaura
    // al montar (solo cliente, así el SSR siempre pinta el saludo y no hay
    // desajuste de hidratación) y se guarda recortada tras cada cambio.
    const restoredRef = useRef(false);
    const [messages, setMessages] = useState<BrainMessage[]>(() => [{ role: 'assistant', content: t('brain.greeting') }]);
    // Handoffs de apertura con el panel desmontado: el contador obliga al
    // panel a aplicar cada apertura aunque llegue con el mismo detalle.
    const openSeqRef = useRef(0);
    const [openDetail, setOpenDetail] = useState<{ detail: OpenBrainDetail | null; seq: number } | null>(null);

    // Las páginas de doctrina (Biblioteca, cartas, lector de una carta) ya no
    // incrustan el Cerebro en mitad del contenido: dejan un marcador oculto
    // con su contexto (ámbito, autores, carta) y el Cerebro sigue siendo el
    // mismo acceso de cabecera que en el resto de la app. Al abrirlo
    // pregunta a esa biblioteca.
    useEffect(() => {
        const doctrinePage = (pathname ?? '').startsWith('/knowledge') || (pathname ?? '').startsWith('/inversores');
        let active = true;
        if (!doctrinePage) {
            queueMicrotask(() => { if (active) setKnowledge(null); });
            return () => { active = false; };
        }
        // Centinela undefined, no null: al navegar de Cartas/Biblioteca a una
        // ficha el marcador desaparece y current nacía null, así que sync
        // veía null === null y NO limpiaba el contexto — el Cerebro abría en
        // modo Cartas desde la ficha (auditoría 2026-12-15).
        let current: HTMLElement | null | undefined = undefined;
        // Solo el marcador necesita observar atributos. El body sigue
        // observando montajes, no cambios de atributos de toda la página.
        const readMarker = (marker: HTMLElement | null) => setKnowledge(readLibraryContext(marker));
        const markerObserver = new MutationObserver(() => {
            if (current && current === document.getElementById(BRAIN_LIBRARY_CONTEXT_ID)) readMarker(current);
        });
        // A handoff can arrive after this effect and before the first queued
        // read. Do not clear the new selection just because its marker is not
        // mounted yet. Later removals and route changes must still clear it.
        const initialOpenSeq = openSeqRef.current;
        const sync = () => {
            const marker = document.getElementById(BRAIN_LIBRARY_CONTEXT_ID);
            if (marker === current) return;
            const handoffBeforeFirstRead = current === undefined && openSeqRef.current !== initialOpenSeq;
            current = marker;
            if (!marker && handoffBeforeFirstRead) return;
            markerObserver.disconnect();
            if (marker) markerObserver.observe(marker, { attributeFilter: [
                'data-scope', 'data-authors', 'data-document-id', 'data-document-title', 'data-thesis-version-id', 'data-ticker',
            ] });
            readMarker(marker);
        };
        queueMicrotask(() => { if (active) sync(); });
        const observer = new MutationObserver(sync);
        observer.observe(document.body, { childList: true, subtree: true });
        return () => { active = false; observer.disconnect(); markerObserver.disconnect(); };
    }, [pathname]);

    // Una apertura sin detalle (botón «Cerebro» de la BottomNav) conserva el
    // contexto vigente, p. ej. el de la Biblioteca; con detalle manda él.
    const openWithDetail = useCallback((detail?: OpenBrainDetail | null) => {
        setIsOpen(true);
        // Desde una ficha (u otra pantalla que no es Biblioteca/Cartas) una
        // apertura nunca hereda el modo Cartas: manda la pantalla actual.
        const doctrinePage = (pathname ?? '').startsWith('/knowledge') || (pathname ?? '').startsWith('/inversores');
        if (detail) setKnowledge(doctrinePage ? knowledgeHandoff(detail) : null);
        // Contexto por origen: sin detalle, el modo Biblioteca/Cartas solo se
        // conserva si la página actual sigue declarando su marcador. Desde
        // una ficha (u otra pantalla) manda esa pantalla, no la anterior.
        else if (!document.getElementById(BRAIN_LIBRARY_CONTEXT_ID)) setKnowledge(null);
        openSeqRef.current += 1;
        setOpenDetail({ detail: detail ?? null, seq: openSeqRef.current });
        void loadBrainPanel();
    }, [pathname]);

    useEffect(() => {
        const openFromNavigation = (event: Event) => {
            const detail = normalizeBrainOpen((event as CustomEvent<OpenBrainDetail>).detail);
            if (detail !== undefined) { clearBrainOpen(); openWithDetail(detail); }
        };
        const endPreview = () => { setIsOpen(false); setOpenDetail(null); };
        window.addEventListener('gerarai:end-brain-preview', endPreview);
        window.addEventListener('gerarai:open-brain', openFromNavigation);
        markBrainReady(true);
        return () => {
            markBrainReady(false);
            window.removeEventListener('gerarai:end-brain-preview', endPreview);
            window.removeEventListener('gerarai:open-brain', openFromNavigation);
        };
    }, [openWithDetail]);

    // Handoff sin carrera: la página-redirect del antiguo /research/assistant
    // escribe el detalle ANTES de navegar y aquí se recoge ya montado (también
    // en la carga directa, donde los efectos hijos corren antes que este).
    useEffect(() => {
        let active = true;
        const seq = openSeqRef.current;
        queueMicrotask(() => {
            if (!active) return;
            const pending = takeBrainOpen(userId, pathname);
            if (pending !== undefined && seq === openSeqRef.current) { openWithDetail(pending); return; }
            // Intención previa al registro: al llegar a la ruta pedida
            // antes del alta, la pregunta queda como borrador (sin
            // enviarse sola) y la intención se consume una sola vez.
            const intent = peekSignupIntent();
            if (intent?.prompt && seq === openSeqRef.current
                && pathname === intent.next.split(/[?#]/)[0]) {
                takeSignupIntent();
                openWithDetail({ question: intent.prompt });
            }
        });
        return () => { active = false; };
    }, [pathname, userId, openWithDetail]);

    useEffect(() => {
        let stored: StoredBrainMessage[] | null = null;
        try {
            stored = restoreConversation(window.sessionStorage.getItem(brainStorageKey(userId)));
        } catch {
            // sessionStorage no disponible: el panel funciona sin persistencia.
        }
        // Restauración desde sessionStorage tras montar: setState diferido,
        // no síncrono dentro del efecto. Y la persistencia NO se habilita
        // hasta aplicar lo restaurado: si no, la primera escritura (el saludo
        // inicial) pisa el historial guardado antes de leerlo.
        let active = true;
        if (stored) queueMicrotask(() => {
            if (!active) return;
            setMessages(stored as BrainMessage[]);
            restoredRef.current = true;
        });
        else restoredRef.current = true;
        return () => { active = false; restoredRef.current = false; };
    }, [userId]);

    useEffect(() => {
        if (!restoredRef.current) return;
        try {
            // Las respuestas de guía se guardan solo como texto: el payload
            // estructurado (secciones y citas tipadas) no viaja a sessionStorage.
            // Las acciones propuestas y la confianza sí: son pequeñas y es lo
            // que mantiene los botones clicables al reabrir el panel. La vista
            // consultada y los riesgos también: sin ellos la respuesta se
            // releía sin saber de qué vista salió ni con qué riesgos.
            window.sessionStorage.setItem(brainStorageKey(userId), serializeConversation(
                messages.filter(isHistoryTurn).map((m) => ({
                    role: m.role,
                    content: m.content,
                    ...(m.citations ? { citations: m.citations } : {}),
                    ...(m.role === 'assistant' && typeof m.viewUsed === 'boolean' ? { viewUsed: m.viewUsed } : {}),
                    ...(m.role === 'assistant' && m.viewLabel ? { viewLabel: m.viewLabel } : {}),
                    ...(m.role === 'assistant' && m.risks?.length ? { risks: m.risks } : {}),
                    ...(m.role === 'assistant' && m.toolTrace?.length ? { toolTrace: m.toolTrace } : {}),
                    ...(m.proposedActions?.length ? { proposedActions: m.proposedActions } : {}),
                    ...(typeof m.confidence === 'number' && m.confidence > 0 ? { confidence: m.confidence } : {}),
                })),
            ));
        } catch {
            // Cuota llena o almacenamiento bloqueado: no pasa nada, se sigue sin persistir.
        }
    }, [messages, userId]);

    if (isOpen) {
        return (
            <Suspense fallback={<BrainPanelLoading tourActive={tourActive} onClose={() => { setIsOpen(false); setOpenDetail(null); }} />}>
                <GlobalBrainPanel
                    userId={userId}
                    availabilityBlocks={availabilityBlocks}
                    knowledge={knowledge}
                    openDetail={openDetail}
                    messages={messages}
                    setMessages={setMessages}
                    onClose={() => { setIsOpen(false); setOpenDetail(null); }}
                    onClearKnowledge={() => setKnowledge(null)}
                    tourActive={tourActive}
                />
            </Suspense>
        );
    }

    // Cerrado no pinta nada: ningún elemento fijo sobre el contenido.
    return null;
}
