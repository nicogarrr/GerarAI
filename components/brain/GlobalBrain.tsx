'use client';

import dynamic from 'next/dynamic';
import { Suspense, useCallback, useEffect, useRef, useState } from 'react';
import { useT } from '@/lib/i18n/client';
import { usePathname } from 'next/navigation';
import { Button } from '@/components/ui/button';
import { BrainGlassesIcon } from '@/components/brain/BrainGlassesIcon';
import { brainStorageKey, restoreConversation, serializeConversation, type StoredBrainMessage } from '@/lib/brain/conversation';
import { BRAIN_LIBRARY_CONTEXT_ID, markBrainReady, normalizeBrainOpen, takeBrainOpen, clearBrainOpen, type OpenBrainDetail, knowledgeHandoff, readLibraryContext, type KnowledgeBrainContext } from '@/lib/brain/open-brain';
import type { BrainMessage } from './GlobalBrainPanel';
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
            className={`fixed z-40 left-[calc(0.5rem+env(safe-area-inset-left))] right-[calc(0.5rem+env(safe-area-inset-right))] top-[calc(var(--shell-top)+0.5rem)] rounded-lg border border-indigo-500/30 bg-slate-950/95 p-4 md:left-auto md:top-0 md:bottom-0 md:right-0 md:h-dvh md:rounded-none md:pr-[env(safe-area-inset-right)] ${tourActive ? 'bottom-[calc(17.5rem+env(safe-area-inset-bottom))] md:w-[min(380px,calc(100vw-2rem))]' : 'bottom-[calc(5rem+env(safe-area-inset-bottom))] md:w-[min(480px,calc(100vw-2rem))] lg:w-[min(560px,calc(100vw-2rem))]'}`}
        >
            <div className="flex items-start justify-between gap-2">
                <span role="status" aria-label={t('brain.loading')} className="mt-2 block h-4 w-1/2 animate-pulse rounded bg-slate-700/60" />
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
 * autenticado: mantiene el gatillo (botón fijo que nunca tapa la BottomNav),
 * los oyentes de apertura (evento gerarai:open-brain, handoff pendiente en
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
    // Pista de apertura: la etiqueta "Pregunta al Cerebro" se ve unos
    // segundos al cargar y se pliega sola (vuelve con hover/foco). Sin ella
    // el botón flotante era un cerebro suelto que nadie tocaba (Tester Nico).
    const [showHint, setShowHint] = useState(true);
    const [knowledge, setKnowledge] = useState<KnowledgeBrainContext | null>(null);
    // A11 (vivo): el flotante es fijo abajo a la derecha y tapa lo que se
    // desplaza bajo él («Niveles de retroceso (1M)» en /research/NVDA, el
    // botón «Extraer» en /knowledge). Al bajar se pliega solo y vuelve al
    // subir o al llegar arriba: el contenido deja de quedar detrás del
    // botón sin renunciar al acceso rápido al Cerebro.
    const [fabHidden, setFabHidden] = useState(false);
    // Tour guiado en marcha: su tarjeta vive en esta misma esquina y el
    // flotante la tapaba (captura de Nicolás 2026-12-13). GuidedTour marca
    // <body data-guided-tour="active"> y aquí el botón se aparta hasta que
    // el tour termina; el paso Cerebro abre el panel por evento, así que
    // no necesita el flotante visible.
    const [tourActive, setTourActive] = useState(false);
    const fabButtonRef = useRef<HTMLButtonElement>(null);

    useEffect(() => {
        const sync = () => setTourActive(document.body.dataset.guidedTour === 'active');
        sync();
        const observer = new MutationObserver(sync);
        observer.observe(document.body, { attributes: true, attributeFilter: ['data-guided-tour'] });
        return () => observer.disconnect();
    }, []);

    useEffect(() => {
        const topThreshold = 120;
        const directionThreshold = 8;
        let lastY = window.scrollY;
        let travel = 0;
        const onScroll = () => {
            const y = Math.max(0, window.scrollY);
            const delta = y - lastY;
            lastY = y;
            if (y <= topThreshold || document.activeElement === fabButtonRef.current) {
                travel = 0;
                setFabHidden(false);
                return;
            }
            if (delta === 0) return;
            const step = delta > 0 ? Math.min(delta, y - topThreshold) : delta;
            // Track consecutive movement, including small wheel/touchpad steps.
            travel = Math.sign(travel) === Math.sign(step) ? travel + step : step;
            if (Math.abs(travel) >= directionThreshold) {
                setFabHidden(travel > 0);
                travel = 0;
            }
        };
        window.addEventListener('scroll', onScroll, { passive: true });
        return () => window.removeEventListener('scroll', onScroll);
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

    useEffect(() => {
        const t = setTimeout(() => setShowHint(false), 4000);
        return () => clearTimeout(t);
    }, []);

    // Las páginas de doctrina (Biblioteca, cartas, lector de una carta) ya no
    // incrustan el Cerebro en mitad del contenido: dejan un marcador oculto
    // con su contexto (ámbito, autores, carta) y el Cerebro sigue siendo el
    // mismo botón pequeño abajo a la derecha que en el resto de la app, plegado
    // hasta que el usuario lo abre. Al abrirlo pregunta a esa biblioteca.
    useEffect(() => {
        let current: HTMLElement | null = null;
        const sync = () => {
            const marker = document.getElementById(BRAIN_LIBRARY_CONTEXT_ID);
            if (marker === current) return;
            current = marker;
            setKnowledge(readLibraryContext(marker));
        };
        let active = true;
        queueMicrotask(() => { if (active) sync(); });
        const observer = new MutationObserver(sync);
        observer.observe(document.body, { childList: true, subtree: true });
        return () => { active = false; observer.disconnect(); };
    }, [pathname]);

    // Una apertura sin detalle (botón «Cerebro» de la BottomNav) conserva el
    // contexto vigente, p. ej. el de la Biblioteca; con detalle manda él.
    const openWithDetail = useCallback((detail?: OpenBrainDetail | null) => {
        setIsOpen(true);
        if (detail) setKnowledge(knowledgeHandoff(detail));
        openSeqRef.current += 1;
        setOpenDetail({ detail: detail ?? null, seq: openSeqRef.current });
        void loadBrainPanel();
    }, []);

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
            if (pending !== undefined && seq === openSeqRef.current) openWithDetail(pending);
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
                messages.map((m) => ({ role: m.role, content: m.content, ...(m.citations ? { citations: m.citations } : {}), ...(m.role === 'assistant' && typeof m.viewUsed === 'boolean' ? { viewUsed: m.viewUsed } : {}), ...(m.role === 'assistant' && m.viewLabel ? { viewLabel: m.viewLabel } : {}), ...(m.role === 'assistant' && m.risks?.length ? { risks: m.risks } : {}), ...(m.proposedActions?.length ? { proposedActions: m.proposedActions } : {}), ...(typeof m.confidence === 'number' && m.confidence > 0 ? { confidence: m.confidence } : {}) })),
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

    const hint = knowledge ? t('brain.hintLibrary') : t('brain.hintBrain');
    const fabAway = fabHidden || tourActive;

    // Burbuja fija: solo escritorio (hidden + md:flex); en móvil el Cerebro
    // vive en la cabecera (HeaderBrainButton) y la BottomNav no lo incrusta.
    // `viewportFit: "cover"` + barra de inicio de iOS: sin el inset la
    // burbuja queda bajo la barra en modo standalone.
    // La pista es decorativa (aria-hidden): el contenedor deja pasar el ratón
    // y solo el botón del Cerebro captura clics. Sin esto, la etiqueta y el
    // propio contenedor tapaban el CTA «Nueva alerta» de /alerts (y cualquier
    // botón que cayera bajo la pastilla en otras páginas).
    // z-40, no z-50: la cabecera pegajosa y los diálogos (Radix) viven en
    // z-50 y el flotante, montado al final del layout, quedaba POR ENCIMA de
    // cualquier diálogo abierto, tapando su esquina y capturando el clic.
    return (
        <div
            data-testid="brain-fab"
            aria-hidden={fabAway || undefined}
            className={`group pointer-events-none fixed bottom-[calc(1rem+env(safe-area-inset-bottom))] right-[calc(1rem+env(safe-area-inset-right))] z-40 hidden items-center gap-2 transition-all duration-300 motion-reduce:transition-none md:flex ${fabAway ? 'translate-y-24 opacity-0' : 'translate-y-0 opacity-100'}`}
        >
            <span
                aria-hidden="true"
                className={`max-w-[calc(100vw-6rem)] truncate rounded-full border border-indigo-500/30 bg-slate-950/90 px-3 py-1.5 text-sm text-indigo-100 shadow-lg motion-safe:transition-all motion-safe:duration-500 ${showHint
                    ? 'translate-x-0 opacity-100'
                    : 'translate-x-2 opacity-0'
                    } group-hover:translate-x-0 group-hover:opacity-100 group-focus-within:translate-x-0 group-focus-within:opacity-100`}
            >
                {hint}
            </span>
            <Button
                onClick={() => { clearBrainOpen(); openWithDetail(); }}
                onPointerDown={() => void loadBrainPanel()}
                ref={fabButtonRef}
                onFocus={() => void loadBrainPanel()}
                aria-label={t('brain.openAria')}
                title={hint}
                tabIndex={fabAway ? -1 : undefined}
                className={`h-12 w-12 p-0 rounded-none shadow-none bg-transparent hover:bg-transparent text-white ${fabAway ? 'pointer-events-none' : 'pointer-events-auto'}`}
            >
                <BrainGlassesIcon className={`h-12 w-12 shrink-0 object-contain ${showHint ? 'brain-breathe' : ''}`} />
            </Button>
        </div>
    );
}
