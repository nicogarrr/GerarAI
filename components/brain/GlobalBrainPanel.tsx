'use client';
import { AiAvailabilityNotice, aiWaitCopy, useAiAvailability, type AiAvailabilityBlocks } from '@/components/ai/AiAvailabilityNotice';
import { readBrainChatModelExpired, subscribeBrainChatModel } from '@/lib/brain/chat-model';
import { TickerSearchInput } from '@/components/search/TickerSearchInput';

import { memo, useCallback, useId, useMemo, useState, useRef, useEffect, useLayoutEffect, useSyncExternalStore } from 'react';
import { usePathname, useSearchParams } from 'next/navigation';
import Link from 'next/link';
import { Button } from '@/components/ui/button';
import { CardContent, CardHeader, CardTitle, CardFooter } from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { InfoTip } from '@/components/ui/info-tip';
import { X, Send, User, Bot, Loader2, Maximize2, Minimize2, Eye, BookOpen } from 'lucide-react';
import { BrainGlassesIcon } from '@/components/brain/BrainGlassesIcon';
import { DialogPortalContainerProvider } from '@/hooks/useDialogPortalContainer';
import { useT, useLocale } from '@/lib/i18n/client';
import { chatWithPortfolio } from '@/lib/actions/brain.actions';
import { isHistoryTurn } from '@/lib/brain/history';
import { aiAvailabilityReasonKey, knownQuotaBlock } from '@/lib/ai/availability-reason';
import { askResearchAssistantAction } from '@/lib/research/assistant-actions';
import type { AssistantResponse } from '@/lib/research/assistant-contract';
import { brainHandoffContext, type OpenBrainDetail, type KnowledgeBrainContext } from '@/lib/brain/open-brain';
import { brainCompanyViewHref, brainPageContext, brainPageView, type BrainCompanyViewKey } from '@/lib/brain/page-context';
import { BrainGuideAnswer } from './BrainGuideAnswer';
import dynamic from 'next/dynamic';

import { BrainAnswerMarkdown, MarkdownLoadingRegisterContext } from './BrainAnswerMarkdown';

// Re-exportado para las pruebas de DOM del pintado markdown.
export { BrainAnswerMarkdown } from './BrainAnswerMarkdown';
import { sanitizePortfolioChatCitations, type PortfolioChatCitation } from '@/lib/chat/citations';
import type { ExpertName, ExpertSummary } from '@/lib/chat/expert-team';
import { BrainExpertTeam } from './BrainExpertTeam';
import { BrainSources } from './BrainSources';
import { BrainSourceSearch } from './BrainSourceSearch';
import { askKnowledgeResult, type LibraryAnswer } from '@/lib/actions/knowledge-chat.actions';
import { isDoctrineLibraryQuestion } from '@/lib/brain/doctrine-route';
import { resolveProposedActions, isInternalHref, type PanelActionId, type ProposedActionItem } from '@/lib/brain/proposed-actions';
import { isImeKey, isSubmitShortcut } from '@/lib/knowledge/analysis';
import { libraryAnswerToText } from '@/lib/knowledge/library-text';

/** Preguntas sugeridas en el idioma elegido (en español, las de BRAIN_SUGGESTED_QUESTIONS / SUGGESTED_QUESTIONS). */
const BRAIN_SUGGESTION_KEYS = ['brain.suggested.general.q1', 'brain.suggested.general.q2', 'brain.suggested.general.q3', 'brain.suggested.general.q4'] as const;
// En la ficha de una empresa las sugerencias hablan de esa empresa (en
// vivo, 11-dic-2026, la ficha no mostraba ninguna sugerencia contextual).
const COMPANY_SUGGESTION_KEYS = ['brain.suggested.company.q1', 'brain.suggested.company.q2', 'brain.suggested.company.q3'] as const;
const COMPANY_TAB_LABELS = {
    resumen: 'brain.panel.companyTabs.resumen',
    tesis: 'brain.panel.companyTabs.tesis',
    finanzas: 'brain.panel.companyTabs.finanzas',
    valoracion: 'brain.panel.companyTabs.valoracion',
    seguimiento: 'brain.panel.companyTabs.seguimiento',
    fuentes: 'brain.panel.companyTabs.fuentes',
} as const satisfies Record<BrainCompanyViewKey, string>;
const LIBRARY_SUGGESTION_KEYS = ['brain.suggested.library.q1', 'brain.suggested.library.q2', 'brain.suggested.library.q3', 'brain.suggested.library.q4'] as const;
// A17: sugerencias de seguimiento tras cada respuesta. Antes las sugerencias
// solo existían con messages.length === 1 y desaparecían tras la primera
// respuesta, justo cuando el usuario ya está dentro del flujo. Genéricas a
// propósito: valen para cartera, empresa y biblioteca sin inventar contexto.
const FOLLOWUP_SUGGESTION_KEYS = ['brain.suggested.followup.q1', 'brain.suggested.followup.q2', 'brain.suggested.followup.q3'] as const;

// Timeout de espera sin contenido: sin ningún token no hay forma de saber
// si sigue llegando algo, así que pasado el plazo el panel lo dice y
// ofrece reintentar. A15 flujos: el plazo NO puede ser menor que el
// presupuesto de la acción de servidor (chat 55 s en
// RESEARCH_TIMEOUTS.CHAT_MS, Biblioteca «respuesta» 60 s en
// askKnowledge): con 30 s el panel declaraba timeout y ofrecía reintentar
// mientras la primera pregunta seguía viva en el backend, y reintentar
// lanzaba una segunda llamada LLM en paralelo (doble cuota, dos
// respuestas entrelazadas). 65 s cubre el mayor presupuesto no-análisis
// con margen; el análisis de doctrina presupuesta 90 s y su plazo es 120 s.
const BRAIN_RESPONSE_TIMEOUT_MS = 65_000;
const BRAIN_ANALYSIS_TIMEOUT_MS = 120_000;

const BrainLibraryAnswer = dynamic(() => import('./BrainLibraryAnswer').then(m => m.BrainLibraryAnswer));

export interface BrainMessage {
    role: 'user' | 'assistant';
    content: string;
    citations?: PortfolioChatCitation[];
    /** Confirmación del backend, vinculada solo a la respuesta que la recibió. */
    viewUsed?: boolean;
    /** Vista que se estaba consultando al preguntar (foto al enviar): la
        respuesta conserva su contexto aunque luego se navegue a otra página. */
    viewLabel?: string;
    experts?: ExpertName[] | null;
    expertsTimedOut?: ExpertName[] | null;
    expertSummary?: ExpertSummary[] | null;
    guide?: AssistantResponse;
    library?: LibraryAnswer;
    /** Acciones propuestas de esta respuesta (chat general): etiqueta y
        destino ya resueltos; sin destino se muestran como texto. */
    proposedActions?: ProposedActionItem[];
    /** Confianza 0-1 de esta respuesta, si el backend la calculó. */
    confidence?: number | null;
    /** Riesgos tipados derivados en servidor de la evidencia (A19). */
    risks?: Array<{ kind: string; detail: string }>;
    /** Traza de herramientas de esta respuesta: que se llamo, con que
        argumentos resumidos y que salio (estilo ROIC, desplegable). */
    toolTrace?: Array<{ tool: string; arguments: Record<string, unknown>; result: string; status: string }>;
    /** Burbuja de error/espera interrumpida, no una respuesta: no lleva
        aviso de «sin fuentes» ni se confunde con contenido del Cerebro. */
    failed?: boolean;
    /** Turno optimista: solo pasa al historial al recibir una respuesta válida. */
    needsReply?: boolean;
}

export interface GlobalBrainPanelProps {
    userId: string;
    availabilityBlocks?: AiAvailabilityBlocks;
    knowledge: KnowledgeBrainContext | null;
    /** Handoff de apertura (evento gerarai:open-brain o sessionStorage): el
        shell lo recibe siempre montado y lo pasa con un contador para que el
        panel lo aplique aunque llegue con el panel ya abierto. */
    openDetail: { detail: OpenBrainDetail | null; seq: number } | null;
    messages: BrainMessage[];
    setMessages: React.Dispatch<React.SetStateAction<BrainMessage[]>>;
    onClose: () => void;
    onClearKnowledge: () => void;
    /** Tour guiado en marcha: el panel se acorta (móvil) / estrecha
        (escritorio) para no quedar bajo la tarjeta del tour, que en el
        paso Cerebro convive con este panel abierto. */
    tourActive?: boolean;
}

type ContextEcho = {
    label: string;
    ticker: string | null;
    company_name: string | null;
    company_resolved: boolean;
};

/**
 * Panel del cerebro global: chunk diferido que GlobalBrain (shell siempre
 * montado en el layout) carga al abrirlo. Panel lateral en escritorio, hoja
 * sobre la BottomNav en móvil; en la biblioteca y las cartas, el mismo panel
 * flotante con el contexto de doctrina de la página.
 * La pastilla identifica la página abierta, no demuestra qué datos usó el
 * servidor. El chat general puede recibir además una vista permitida.
 */
export function GlobalBrainPanel({ userId, availabilityBlocks, knowledge, openDetail, messages, setMessages, onClose, onClearKnowledge, tourActive = false }: GlobalBrainPanelProps) {
    const t = useT();
    const sourcePrefix = useId();
    const sourceIndex = useMemo(() => conversationCitations(messages, sourcePrefix), [messages, sourcePrefix]);
    const pathname = usePathname();
    const search = useSearchParams();
    const page = brainPageContext(pathname, t);
    const view = brainPageView(page, search);
    const chatPage = page && view ? { ...page, view } : page;
    const contextKey = JSON.stringify([pathname, view]);
    // El panel solo se monta al abrirlo (chunk diferido desde GlobalBrain):
    // precarga el renderizador de markdown nada más montar, antes de que
    // llegue la primera respuesta, para que no se note la carga diferida.
    useEffect(() => {
        void import('react-markdown');
    }, []);
    const [isMaximized, setIsMaximized] = useState(false);
    // Never switch an expired opt-in to a different provider automatically.
    const expiredModel = useSyncExternalStore(subscribeBrainChatModel, readBrainChatModelExpired, () => false);
    // Modo guía (asistente de research unificado): con ticker en el selector el
    // Cerebro pregunta a /api/research/assistant en vez de al chat general.
    const [author, setAuthor] = useState('');
    const [analysis, setAnalysis] = useState(false);
    // El handoff vigente al montar se aplica en el estado inicial (el shell ya
    // lo tenía cuando pidió el chunk): el panel no abre con el input vacío un
    // tick antes de enseñar la pregunta precargada. Handoffs posteriores con
    // el panel ya abierto los aplica el efecto de más abajo (por seq).
    const initialHandoff = openDetail ? brainHandoffContext(openDetail.detail) : null;
    const [guideTicker, setGuideTicker] = useState(initialHandoff?.ticker ?? '');
    // Filtro por empresa del chat de biblioteca (W-G7): con ticker, la
    // doctrina solo se busca en los documentos enlazados a esa empresa.
    const [libraryTicker, setLibraryTicker] = useState(knowledge?.ticker ?? '');
    // El selector de ticker de la guía queda plegado tras un botón: un input
    // suelto en la cabecera parecía herramienta de desarrollo. Con ticker
    // activo (o al abrirlo) se muestra siempre.
    const [showGuideInput, setShowGuideInput] = useState(false);
    const [reviewId, setReviewId] = useState<number | undefined>(initialHandoff?.reviewId);

    const [replyEcho, setReplyEcho] = useState<{ contextKey: string; echo: ContextEcho } | null>(null);
    const echo = replyEcho?.contextKey === contextKey ? replyEcho.echo : null;
    const [input, setInput] = useState(() => openDetail?.detail?.question?.slice(0, 2000) ?? '');
    const [readingSources, setReadingSources] = useState(false);
    const [loading, setLoading] = useState(false);
    // Segundos esperando la respuesta en curso (A21 escritorio): la espera
    // puede llegar a 65 s (120 s en análisis) y antes solo había un spinner
    // sin texto visible, indistinguible de un cuelgue.
    const [elapsedSeconds, setElapsedSeconds] = useState(0);
    // Generación del envío en curso: «Dejar de esperar» la incrementa y la
    // respuesta tardía de ese envío se descarta al llegar (la petición puede
    // seguir en el servidor; no se promete cancelarla, solo no mostrarla).
    const sendGenerationRef = useRef(0);
    // Estado de timeout de espera (ver constantes de arriba): la última
    // pregunta enviada, para reenviarla tal cual con el botón de reintento.
    const [timedOut, setTimedOut] = useState(false);
    const [lastQuestion, setLastQuestion] = useState<string | null>(null);
    // Última pregunta que terminó en error del proveedor/red: un solo botón
    // de reintento junto al error, sin obligar a reescribirla ni a buscarla
    // en el cuadro de texto. Se limpia al reenviar o al responder bien.
    const [retryQuestion, setRetryQuestion] = useState<string | null>(null);
    const [copied, setCopied] = useState<number | null>(null);
    const [copyFailed, setCopyFailed] = useState<number | null>(null);
    const scrollRef = useRef<HTMLDivElement>(null);
    const inputRef = useRef<HTMLInputElement | HTMLTextAreaElement>(null);
    const dialogRef = useRef<HTMLDialogElement>(null);
    const [portalContainer, setPortalContainer] = useState<HTMLDialogElement | null>(null);
    const setDialogRef = useCallback((node: HTMLDialogElement | null) => {
        dialogRef.current = node;
        setPortalContainer(node);
    }, []);
    const onCloseRef = useRef(onClose);
    useEffect(() => { onCloseRef.current = onClose; });
    const closePanel = useCallback(() => dialogRef.current?.close(), []);
    // Acción local del panel («Pregunta por un ticker»): abre el selector de
    // ticker de la cabecera y lo enfoca. Ref como onCloseRef: onClearKnowledge
    // llega nuevo en cada render del shell y el callback debe ser estable
    // para no repintar las burbujas memoizadas.
    const tickerWrapRef = useRef<HTMLDivElement | null>(null);
    const onClearKnowledgeRef = useRef(onClearKnowledge);
    useEffect(() => { onClearKnowledgeRef.current = onClearKnowledge; });
    const handlePanelAction = useCallback((action: PanelActionId) => {
        if (action !== 'focus-ticker') return;
        onClearKnowledgeRef.current();
        setShowGuideInput(true);
        // El selector se monta al abrirlo: enfocar tras el pintado.
        window.setTimeout(() => {
            tickerWrapRef.current?.querySelector('input')?.focus();
        }, 0);
        // setShowGuideInput es estable: declararlo deja que React Compiler
        // preserve la memoizacion (sin el, eslint error y compilacion omitida).
    }, [setShowGuideInput]);
    // Handoffs de apertura: el shell (GlobalBrain) los recibe siempre montado
    // y pasa el detalle con un contador; cada apertura sustituye el anclaje
    // anterior, incluso sin review_id.
    const [handoffReadySeq, setHandoffReadySeq] = useState(openDetail?.seq ?? 0);
    const [preflightRevision, setPreflightRevision] = useState(0);
    const handledAutoSendSeq = useRef<number | null>(null);
    const latestOpenSeq = useRef(openDetail?.seq);
    useLayoutEffect(() => {
        latestOpenSeq.current = openDetail?.seq;
        return () => { latestOpenSeq.current = undefined; };
    }, [openDetail?.seq]);
    const appliedSeqRef = useRef(openDetail?.seq ?? 0);
    useEffect(() => {
        if (!openDetail || openDetail.seq === appliedSeqRef.current) return;
        appliedSeqRef.current = openDetail.seq;
        const context = brainHandoffContext(openDetail.detail);
        setReadingSources(false);
        setAuthor('');
        setAnalysis(false);
        setGuideTicker(context.ticker);
        setReviewId(context.reviewId);
        // No conservar un borrador previo al cambiar explícitamente de contexto.
        if (openDetail.detail) setInput(openDetail.detail.question ?? '');
        // Schedule only after the new context and input have committed.
        setHandoffReadySeq(openDetail.seq);
    }, [openDetail]);

    // Nº de burbujas esperando el chunk de markdown: alimenta la región viva
    // estable del diálogo (siempre montada, se llena al cargar y se vacía al
    // terminar). Varios fallbacks activos cuentan como UNA carga: el texto no
    // cambia mientras el contador siga por encima de cero.
    const [markdownLoadingCount, setMarkdownLoadingCount] = useState(0);
    const registerMarkdownLoading = useCallback(() => {
        setMarkdownLoadingCount((c) => c + 1);
        return () => setMarkdownLoadingCount((c) => Math.max(0, c - 1));
    }, []);

    // Estable entre renders (solo usa setCopied): así BrainMessageBubble
    // (memo) no se vuelve a pintar al teclear en el campo de mensaje.
    const copyMessage = useCallback(async (index: number, content: string) => {
        try {
            await navigator.clipboard.writeText(content);
            setCopyFailed(null);
            setCopied(index);
        } catch {
            // Sin feedback el boton seguia diciendo "Copiar" y el usuario no
            // sabia que el portapapeles habia rechazado la escritura.
            setCopied(null);
            setCopyFailed(index);
        }
    }, []);

    // Al cambiar el contexto de conocimiento (página de biblioteca o handoff) el
    // modo guía se reinicia: es lo que hacía el shell antes del split. Ajuste
    // durante el render (reset al cambiar un valor), no efecto.
    const [previousKnowledge, setPreviousKnowledge] = useState(knowledge);
    if (previousKnowledge !== knowledge) {
        setPreviousKnowledge(knowledge);
        setReadingSources(false);
        setGuideTicker('');
        setReviewId(undefined);
        setAuthor('');
        setAnalysis(false);
        setLibraryTicker(knowledge?.ticker ?? '');
    }

    const tabLabel = view?.kind === 'company' ? t(COMPANY_TAB_LABELS[view.tab])
        : view?.tab === 'inteligencia' ? t('nav.items.inteligencia')
        : view?.tab === 'riesgo' ? t('nav.items.exposiciones') : null;
    // La vista activa se identifica incluso si el servidor no la consultó.
    // No reinterpretar un eco de empresa del chat como un cambio de pestaña.
    const viewing = knowledge?.documentTitle ?? (view && tabLabel && page?.label
        ? `${page.label} · ${tabLabel}` : echo?.label ?? page?.label ?? null);
    const viewingHref = view?.kind === 'company' && page?.ticker ? brainCompanyViewHref(page.ticker, view.tab)
        : view?.kind === 'portfolio' && view.tab === 'inteligencia' ? `/portfolio/intelligence?years=${view.years}`
        : echo?.ticker && (!page?.ticker || echo.ticker !== page.ticker) ? `/research/${encodeURIComponent(echo.ticker)}`
        : page?.path ?? null;
    // Foto de la vista para la respuesta que se envíe desde aquí: solo la
    // página y su pestaña, nunca el eco de una respuesta anterior (la
    // pastilla sí puede mostrarlo; la atribución de datos, no).
    const viewSnapshot = view && page?.label ? (tabLabel ? `${page.label} · ${tabLabel}` : page.label) : null;
    const viewingText = viewing ? t('brain.panel.pageHint', { label: viewing }) : undefined;
    const viewingContent = viewing ? (
        <>
            <Eye aria-hidden="true" className="h-3.5 w-3.5 shrink-0 sm:hidden" />
            <span aria-hidden="true" className="min-w-0 truncate sm:hidden">{!knowledge && tabLabel ? tabLabel : viewing}</span>
            <span className="sr-only sm:not-sr-only sm:min-w-0 sm:truncate">{viewingText}</span>
        </>
    ) : null;

    useEffect(() => {
        if (scrollRef.current) {
            // Con movimiento reducido el salto es instantaneo (WCAG 2.3.3).
            // jsdom no implementa matchMedia: typeof protege los tests.
            const reduce =
                typeof window.matchMedia === 'function' &&
                window.matchMedia('(prefers-reduced-motion: reduce)').matches;
            scrollRef.current.scrollTo({
                top: scrollRef.current.scrollHeight,
                behavior: reduce ? 'auto' : 'smooth',
            });
        }
    }, [messages, isMaximized]);

    // Si una respuesta tardía llega después del timeout, el aviso ya no
    // tiene sentido: el mensaje nuevo lo sustituye.
    useEffect(() => {
        if (messages.length > 0) setTimedOut(false);
    }, [messages]);

    // Temporizador del timeout de espera: arranca con cada envío y se
    // cancela al llegar la respuesta (loading a false) o al desmontar. Al
    // disparar, el "escribiendo" termina en estado de timeout honesto: la
    // petición original puede seguir viva en segundo plano y, si responde,
    // su mensaje llega igual (ver efecto de arriba).
    const responseTimeoutMs = knowledge && analysis ? BRAIN_ANALYSIS_TIMEOUT_MS : BRAIN_RESPONSE_TIMEOUT_MS;
    useEffect(() => {
        if (!loading) return;
        const id = window.setTimeout(() => {
            setTimedOut(true);
            setLoading(false);
        }, responseTimeoutMs);
        return () => window.clearTimeout(id);
    }, [loading, responseTimeoutMs]);

    // Contador visible de la espera: arranca en 0 con cada envío y se para
    // al llegar la respuesta, al timeout o al dejar de esperar.
    useEffect(() => {
        if (!loading) return;
        const startedAt = Date.now();
        const id = window.setInterval(() => {
            setElapsedSeconds(Math.floor((Date.now() - startedAt) / 1000));
        }, 1000);
        return () => window.clearInterval(id);
    }, [loading]);

    // Un cambio de ruta o filtro compatible invalida el eco anterior.
    const [previousContextKey, setPreviousContextKey] = useState(contextKey);
    if (previousContextKey !== contextKey) {
        setPreviousContextKey(contextKey);
        setReadingSources(false);
        setReplyEcho(null);
    }

    // Native modal owns top layer, inertness, focus containment and Escape.
    // No body scrollbar mutation and no manual aria-hidden/inert restoration.
    useEffect(() => {
        const dialog = dialogRef.current;
        if (!dialog) return;
        const onNativeClose = () => {
            // StrictMode cleanup can queue close before a modal reopens.
            if (!dialog.open) onCloseRef.current();
        };
        dialog.addEventListener('close', onNativeClose);
        // En el paso Cerebro el tour debe seguir siendo interactivo. Un
        // diálogo modal vuelve inertes sus botones aunque estén visibles.
        const next = document.querySelector<HTMLButtonElement>('[data-brain-tour-next]');
        if (next) {
            if (!dialog.open) dialog.show();
            next.focus({ preventScroll: true });
        } else {
            if (!dialog.open) dialog.showModal();
            inputRef.current?.focus();
        }
        return () => {
            dialog.removeEventListener('close', onNativeClose);
            if (dialog.open) dialog.close();
        };
    }, []);

    // La sintesis de Biblioteca usa la cadena de chat (knowledge_chat.ask_library:
    // create_chat_llm_provider, task="chat"), no la de analisis: la disponibilidad
    // que predice "fragmentos o sintesis" en el pie es la de chat (A15/A16).
    // Con 'analysis' el pie prometia fragmentos cuando un respaldo de chat si
    // podia sintetizar, y callaba cuando analysis estaba degradada pero la
    // sintesis acababa en fragmentos.
    const availability = useAiAvailability('chat', availabilityBlocks);

    // Modo conocimiento (Biblioteca): NO depende de la cuota de IA. El
    // backend degrada a fragmentos literales con citas cuando la síntesis
    // no está disponible (knowledge_chat.ask_library, status "fragmentos"),
    // así que la pausa de cuota no bloquea el envío ni las sugerencias
    // aquí (A13-H2). El chat general y el modo análisis sí siguen
    // bloqueados por disponibilidad.
    const isKnowledgeMode = !!knowledge;

    const preflightPending = useRef(false);
    // Un estado ya conocido manda sobre «comprobando»: al revalidar una pausa
    // confirmada el envío sigue bloqueado por la pausa (con su motivo y su
    // renovación), no por una comprobación genérica; y si el estado conocido
    // permitía enviar (degradado), revalidar no lo bloquea — el preflight de
    // handleSend vuelve a leer antes de gastar cuota. «Comprobando» solo
    // bloquea cuando aún no se conoce ningún estado.
    // Fail-fast de cuota conocida (móvil 2026-12-14): cuota del proveedor
    // agotada —con o sin fecha de renovación en la respuesta de la API—;
    // enviar tardaba >20 s en la cadena de respaldos y devolvía un error
    // genérico (y avisos RAG parciales sin fuentes). Se bloquea como una
    // pausa, con la espera o la fecha en el aviso del pie si la API las
    // da; la Biblioteca (fragmentos con citas) no se bloquea.
    const quotaBlocked = knownQuotaBlock(availability.status);
    const availabilityUnknown = !availability.status && availability.failed;
    const offerSourceSearch = !knowledge && (quotaBlocked || availability.status?.state === 'paused' || availabilityUnknown);
    const preserveDraft = readingSources || (offerSourceSearch && !!input.trim());
    const isGeneralChat = (question: string) => !isKnowledgeMode && !guideTicker.trim() && !isDoctrineLibraryQuestion(question.trim());
    const retiredSelection = expiredModel && isGeneralChat(input);
    const providerBlocked = !isKnowledgeMode && (quotaBlocked || (availability.status
        ? !availability.status.can_start
        : availability.checking || availabilityUnknown || (!availability.canStart && !availability.failed)));
    const availabilityBlocksSend = providerBlocked || retiredSelection;
    const blockedCopy = (status: NonNullable<typeof availability.status>) => {
        if (quotaBlocked) return `${t('brain.aiAvailability.paused')} ${t('brain.aiAvailability.reasonQuota')}`;
        const reasonKey = aiAvailabilityReasonKey(status);
        return reasonKey ? t(reasonKey) : status.state === 'off'
            ? t('brain.aiAvailability.off') : t('brain.aiAvailability.paused');
    };
    const availabilityReason = retiredSelection ? t('brain.panel.expiredModel')
        : availability.status ? blockedCopy(availability.status)
        : availability.checking ? t('brain.aiAvailability.checking') : t('brain.aiAvailability.unknown');

    // 429 con el chat ya lanzado: la acción propaga motivo y espera; la
    // burbuja los compone aquí con el mismo formateador del pie.
    const rateLimitedMessage = (result: { quotaExhausted?: boolean; retryAfterSeconds?: number | null }) => {
        const base = result.quotaExhausted ? t('brain.panel.rateLimitedQuota') : t('brain.panel.rateLimited');
        return result.retryAfterSeconds ? `${base} ${aiWaitCopy(t, result.retryAfterSeconds)}` : base;
    };

    // El botón deshabilitado se ve deshabilitado (gris, sin morado) y dice
    // por qué: título + aria-label con el motivo, y el aviso visible del pie
    // cuando el bloqueo es la disponibilidad.
    const sendTooShort = !!knowledge && (input.trim().length < 3 || input.trim().length > 1200);
    const sendDisabled = loading || availabilityBlocksSend || !input.trim() || sendTooShort;
    const sendDisabledReason = loading
        ? null
        : availabilityBlocksSend
            ? availabilityReason
            : !input.trim()
                ? t('brain.panel.sendDisabledEmpty')
                : sendTooShort
                    ? t('brain.panel.questionLength')
                    : null;

    // Consulta al RAG de doctrina: la comparten el modo biblioteca (knowledge)
    // y el enrutado de preguntas "de biblioteca" del chat general.
    async function askLibrary(userMsg: string, scope: 'letters' | 'library', docAuthor: string, mode: 'respuesta' | 'analisis', documentId?: number, ticker?: string, generation?: number) {
        // Si el usuario dejó de esperar, la respuesta tardía se descarta.
        const stale = () => generation !== undefined && sendGenerationRef.current !== generation;
        try {
            const outcome = await askKnowledgeResult(userMsg, scope, docAuthor, mode, page, documentId, ticker,
                ...(knowledge?.thesisVersionId ? [knowledge.thesisVersionId] as const : []));
            if (stale()) return;
            if (!outcome.ok) {
                setRetryQuestion(userMsg);
                setMessages(prev => [...prev, { role: 'assistant', content: outcome.message, failed: true }]);
                return;
            }
            const result = outcome.answer;
            setMessages(prev => [...prev, { role: 'assistant', content: libraryAnswerToText(result, t), library: result }]);
        } catch (error) {
            if (stale()) return;
            const expired = typeof error === 'object' && error !== null && 'statusCode' in error && error.statusCode === 401;
            const message = expired ? t('brain.panel.sessionExpired') : error instanceof Error && /sesión|sesi[oó]n|401/i.test(error.message) ? error.message : t('brain.panel.libraryError');
            setRetryQuestion(userMsg);
            setMessages(prev => [...prev, { role: 'assistant', content: message, failed: true }]);
        } finally { if (!stale()) setLoading(false); }
    }

    async function handleSend(question?: string, handoffSeq?: number, retryFocusFrom?: HTMLButtonElement) {
        const rawAtSend = question ?? input;
        const text = rawAtSend.trim();
        if (readingSources || !text || loading || preflightPending.current) return;
        const dialogAtSend = dialogRef.current;
        const openSeqAtSend = handoffSeq ?? openDetail?.seq;
        // En pausa no se añade ninguna burbuja: el aviso del pie (la única
        // fuente) ya dice el motivo y la espera. Antes se añadía una burbuja
        // por intento y el mensaje salía TRES veces a la vez (burbuja, aviso
        // del pie y motivo dentro del aviso), y al maximizar la burbuja se
        // duplicaba (auditoría en vivo, 11-dic-2026). En modo conocimiento
        // no hay bloqueo que respetar: la Biblioteca responde con
        // fragmentos literales aunque la síntesis esté en pausa (A13-H2).
        if (!isKnowledgeMode) {
            if (providerBlocked || (isGeneralChat(text) && readBrainChatModelExpired())) {
                return;
            }
            preflightPending.current = true;
            try {
                if (typeof availability.refreshStatus === 'function') {
                    const check = await availability.refreshStatus();
                    if ((handoffSeq !== undefined && latestOpenSeq.current !== handoffSeq) || check.kind === 'superseded') return;
                    const block = check.kind === 'known' ? (!check.status.can_start || knownQuotaBlock(check.status) ? check.status : null) : check.lastBlock;
                    if (block || check.kind === 'unreachable') {
                        // El aviso del pie ya dice el motivo (pausa o estado
                        // sin comprobar, con su reintento); no se añade
                        // burbuja ni se envía a ciegas contra el proveedor.
                        return;
                    }
                } else if (!availability.canStart) {
                    const canStart = await availability.refresh();
                    if (handoffSeq !== undefined && latestOpenSeq.current !== handoffSeq) return;
                    if (!canStart) {
                        // El aviso del pie ya dice el motivo; no se añade burbuja.
                        return;
                    }
                }
            } finally {
                preflightPending.current = false;
                setPreflightRevision(revision => revision + 1);
            }
        }

        // A manual send also belongs to this opening. Native close() sets
        // open=false before its close event and before availability cleanup.
        if (!dialogAtSend?.open || dialogRef.current !== dialogAtSend || latestOpenSeq.current !== openSeqAtSend) return;
        // A second tab could change the preference during the async preflight.
        if (isGeneralChat(text) && readBrainChatModelExpired()) return;
        const userMsg = text;
        // Move focus before hiding the keyboard-activated retry; never steal
        // it if the user moved elsewhere while availability was being checked.
        if (retryFocusFrom && document.activeElement === retryFocusFrom) inputRef.current?.focus();
        setLastQuestion(userMsg);
        setRetryQuestion(null);
        const history = messages.filter(isHistoryTurn).map(({ role, content }) => ({ role, content }));
        const turn: BrainMessage = { role: 'user', content: userMsg, needsReply: true };
        setMessages(prev => [...prev.filter(isHistoryTurn), turn]);
        // No borres lo que el usuario haya editado durante la comprobación.
        // Se borra solo si el borrador no cambió desde el envío (la
        // comprobación de disponibilidad va con await y el usuario pudo
        // seguir escribiendo). Se compara con el texto TAL COMO se envió:
        // con el recortado (`userMsg`) un envío con espacios alrededor no
        // coincidía nunca y el borrador no se limpiaba.
        setInput(current => current === rawAtSend ? '' : current);
        setElapsedSeconds(0);
        setLoading(true);
        setTimedOut(false);
        const generation = ++sendGenerationRef.current;
        const stale = () => sendGenerationRef.current !== generation;
        const recover = (message?: string) => {
            if (stale()) return;
            if (latestOpenSeq.current === openDetail?.seq) {
                setInput(current => current || rawAtSend);
            }
            if (message) setRetryQuestion(userMsg);
            if (message) setMessages(prev => [...prev, { role: 'assistant', content: message, failed: true }]);
            else setMessages(prev => prev.filter(item => item !== turn));
        };

        if (knowledge) {
            await askLibrary(userMsg, knowledge.scope, author, analysis ? 'analisis' : 'respuesta', knowledge.documentId, libraryTicker.trim() || undefined, generation);
            return;
        }
        const cleanTicker = guideTicker.trim().toUpperCase();
        if (cleanTicker) {
            // Modo guía: asistente de research (solo lectura), secciones y citas tipadas.
            if (userMsg.length < 3 || userMsg.length > 2000) {
                setMessages(prev => [...prev, { role: 'assistant', content: t('brain.panel.questionLength') }]);
                setLoading(false);
                return;
            }
            try {
                const result = await askResearchAssistantAction({
                    mode: 'guide',
                    question: userMsg,
                    ticker: cleanTicker,
                    ...(reviewId ? { review_id: reviewId } : {}),
                    page,
                    history,
                });
                if (stale()) return;
                if (result.context) setReplyEcho({ contextKey, echo: result.context });
                setMessages(prev => [...prev, {
                    role: 'assistant',
                    content: result.answer?.trim() ? result.answer : t('brain.panel.guideEmpty', { ticker: cleanTicker }),
                    guide: result,
                }]);
            } catch {
                recover(t('brain.panel.guideError'));
            } finally {
                if (!stale()) setLoading(false);
            }
            return;
        }
        // Pregunta "de biblioteca" sin contexto de doctrina ni guía de ticker:
        // va al RAG de doctrina con citas (autor, carta, página), no al chat
        // general, que la respondía desde otros datos (informe QA 5-dic).
        // Doctrina + cartera o + ticker sigue en el chat general (ruta mixta
        // o de empresa), que la biblioteca no puede reproducir.
        if (isDoctrineLibraryQuestion(userMsg)) {
            await askLibrary(userMsg, 'library', '', 'respuesta', undefined, undefined, generation);
            return;
        }
        try {
            const result = await chatWithPortfolio(userMsg, userId, chatPage, history);
            if (stale()) return;
            if (result.context) setReplyEcho({ contextKey, echo: result.context });
            if (result.success) {
                const reply: BrainMessage = {
                    role: 'assistant', content: result.message, citations: sanitizePortfolioChatCitations(result.citations),
                    viewUsed: view && typeof result.context?.view_used === 'boolean' ? result.context.view_used : undefined,
                    viewLabel: view && typeof result.context?.view_used === 'boolean' && viewSnapshot ? viewSnapshot : undefined,
                    experts: result.experts, expertsTimedOut: result.expertsTimedOut, expertSummary: result.expertSummary,
                    proposedActions: resolveProposedActions(result.proposedActions ?? [], result.proposedActionTargets),
                    confidence: result.confidence ?? null, risks: result.risks ?? [], toolTrace: result.toolTrace ?? [],
                };
                if (!hasVisibleAssistantReply(reply)) {
                    recover(t('brain.panel.responseError'));
                    return;
                }
                setMessages(prev => [...prev, reply]);
            } else if (result.rateLimited && result.quotaExhausted && typeof availability.recordQuotaPause === 'function') {
                availability.recordQuotaPause(result.retryAfterSeconds, result.quotaResetsAt);
                recover(); // El pie ya muestra la causa y la renovación: no repetirlas en una burbuja.
            } else if (result.rateLimited) {
                recover(rateLimitedMessage(result));
            } else {
                recover(result.message || t('brain.panel.unknownError'));
            }
        } catch {
            recover(t('brain.panel.responseError'));
        } finally {
            if (!stale()) setLoading(false);
        }
    }

    // Dejar de esperar (A21 escritorio): no cancela la petición en el
    // servidor —no se promete—, pero libera el panel al momento, descarta
    // la respuesta tardía (generación) y devuelve la pregunta al cuadro
    // para editarla o reenviarla. La nota en la conversación lo dice tal cual.
    const stopWaiting = () => {
        if (!loading) return;
        sendGenerationRef.current += 1;
        setLoading(false);
        setTimedOut(false);
        setMessages(prev => [...prev, { role: 'assistant', content: t('brain.panel.stoppedWaiting'), failed: true }]);
        setInput(current => current.trim() ? current : (lastQuestion ?? current));
        inputRef.current?.focus();
    };

    // Reintento tras el timeout: reenvía la última pregunta tal cual.
    // handleSend admite la pregunta como argumento, así que no hace falta
    // pasar por el input; la ref mantiene el handleSend vigente (sin ella
    // el callback capturaría el estado de un render viejo).
    const handleSendRef = useRef(handleSend);
    useEffect(() => { handleSendRef.current = handleSend; });

    // A normal handoff only fills the box. The explicitly labeled buttons
    // opt in to the same availability and send path as panel suggestions.
    useEffect(() => {
        const raw = openDetail?.detail?.question;
        if (!openDetail || openDetail.detail?.send !== true || !raw?.trim()
            || handoffReadySeq !== openDetail.seq || handledAutoSendSeq.current === openDetail.seq) return;
        // A blocked handoff stays a draft even if Settings changes while availability is loading.
        if (!knowledge && !guideTicker.trim() && !isDoctrineLibraryQuestion(raw.trim()) && readBrainChatModelExpired()) {
            handledAutoSendSeq.current = openDetail.seq;
            return;
        }
        if (availability.checking || loading || preflightPending.current) return;
        handledAutoSendSeq.current = openDetail.seq;
        if (input === raw) void handleSendRef.current(raw, openDetail.seq);
    }, [availability.checking, guideTicker, handoffReadySeq, input, knowledge, loading, openDetail, preflightRevision]);
    const handleRetry = useCallback((event: React.MouseEvent<HTMLButtonElement>) => {
        if (!lastQuestion || loading) return;
        setTimedOut(false);
        // Keyboard/assistive activation; pointer retry does not open a mobile keyboard.
        void handleSendRef.current(lastQuestion, undefined, event.detail === 0 ? event.currentTarget : undefined);
    }, [lastQuestion, loading, setTimedOut]);

    // Panel: lateral derecho a toda altura en escritorio; hoja sobre la
    // BottomNav en móvil. Ancho acotado (480 px desde md, 560 px desde lg,
    // nunca más que el viewport menos 2 rem) para no tapar media pantalla
    // en anchos intermedios; quien necesite más tiene el botón de maximizar.
    // En móvil suma el safe-area lateral (notch en horizontal) y deja la
    // BottomNav libre abajo: bottom 5 rem = barra (3,5 rem) + hueco.
    const panel = (
        <MarkdownLoadingRegisterContext.Provider value={registerMarkdownLoading}>
        <dialog
            ref={setDialogRef}
            aria-labelledby="global-brain-title"
            aria-busy={loading}
            onClick={(event) => {
                // Tocar fuera cierra (en móvil no hay Escape y la X queda
                // lejos del pulgar): el clic en el backdrop del diálogo
                // modal llega con target === el propio <dialog>; los clics
                // dentro (incluidos popovers portados al diálogo) no.
                if (event.target === event.currentTarget) closePanel();
            }}
            className={`[&_[data-slot=popover-content]]:min-w-56 fixed z-50 m-0 h-auto w-auto max-h-none max-w-none open:flex flex-col rounded-lg border border-indigo-500/30 p-0 text-card-foreground shadow-2xl transition-[width,height,transform,opacity] duration-300 motion-reduce:transition-none [&:modal]:overscroll-contain bg-surface-1 backdrop:bg-black/60 backdrop:overflow-hidden backdrop:overscroll-contain ${isMaximized
            ? // Maximizado el panel cubre casi toda la pantalla: fondo sólido,
              // sin transparencia; con /95 la barra inferior se veía detrás
              // del campo de texto (informe UX 29-oct, punto 9).
              'top-[calc(1rem+env(safe-area-inset-top))] bottom-[calc(1rem+env(safe-area-inset-bottom))] left-[calc(1rem+env(safe-area-inset-left))] right-[calc(1rem+env(safe-area-inset-right))] w-auto h-auto bg-surface-1'
            : tourActive
              // Con el tour en marcha la tarjeta vive abajo (móvil) o a la
              // izquierda (escritorio): el panel deja ese sitio libre en
              // vez de quedar tapado por ella (solape onboarding/Cerebro).
              ? 'left-[calc(0.5rem+env(safe-area-inset-left))] right-[calc(0.5rem+env(safe-area-inset-right))] bottom-[calc(17.5rem+env(safe-area-inset-bottom))] top-[calc(var(--shell-top)+0.5rem)] bg-surface-1 md:left-auto md:top-0 md:bottom-0 md:right-0 md:w-[min(380px,calc(100vw-2rem))] md:h-dvh md:rounded-none md:border-y-0 md:border-r-0 md:pr-[env(safe-area-inset-right)]'
              : 'left-[calc(0.5rem+env(safe-area-inset-left))] right-[calc(0.5rem+env(safe-area-inset-right))] bottom-[calc(5rem+env(safe-area-inset-bottom))] top-[calc(var(--shell-top)+0.5rem)] bg-surface-1 md:left-auto md:top-0 md:bottom-0 md:right-0 md:w-[min(480px,calc(100vw-2rem))] md:h-dvh md:rounded-none md:border-y-0 md:border-r-0 md:pr-[env(safe-area-inset-right)] lg:w-[min(560px,calc(100vw-2rem))]'
            }`}
        >
            <DialogPortalContainerProvider value={portalContainer}>
            {/* Región viva ESTABLE del diálogo: montada siempre y vacía; se
                rellena mientras haya burbujas esperando el chunk de markdown y
                se vacía al terminar (un solo anuncio por episodio de carga). */}
            <div role="status" className="sr-only">{markdownLoadingCount > 0 ? t('brain.answerLoading') : ''}</div>
            {/* Móvil (<sm): áreas táctiles de 44 px; el título y la pastilla de
                página se abrevian a la vista pero conservan el texto completo
                para lectores de pantalla. La cabecera ENVUELVE (flex-wrap): con
                flex-nowrap la suma icono+título+«Ticker»+pastilla+3 acciones
                (44 px cada una) superaba los 390 px y el botón de cerrar
                salía recortado fuera del panel. Ahora la pastilla baja a su
                propia línea antes de empujar las acciones fuera. */}
            <CardHeader className="shrink-0 gap-x-1 gap-y-1 space-y-0 px-2 py-2 sm:gap-y-1.5 sm:p-4 border-b border-indigo-500/20 flex flex-row flex-wrap items-center justify-between bg-surface-1">
                <div className="flex min-w-0 flex-1 flex-wrap items-center gap-1.5 sm:flex-initial sm:gap-2">
                    <BrainGlassesIcon className="h-8 w-8 shrink-0 object-contain sm:h-9 sm:w-9" />
                    <CardTitle as="h2" id="global-brain-title" className="shrink-0 text-base font-semibold sm:text-lg">
                        <span aria-hidden="true" className="sm:hidden">{t('brain.panel.titleShort')}</span>
                        <span className="sr-only sm:not-sr-only sm:whitespace-nowrap">{t('brain.panel.title')}</span>
                    </CardTitle>
                    <InfoTip label={t('brain.panel.title')}><p>{t('brain.panel.disclaimer')}</p></InfoTip>
                    {!readingSources && <>
                    {showGuideInput || guideTicker ? (
                        <div ref={tickerWrapRef} className="w-[4.5rem] shrink-0 sm:w-20">
                        <TickerSearchInput
                            value={guideTicker}
                            onValueChange={(value) => { onClearKnowledge(); setGuideTicker(value); setReviewId(undefined); }}
                            onSelect={(stock) => { onClearKnowledge(); setGuideTicker(stock.symbol); setReviewId(undefined); }}
                            onBlur={() => { if (!guideTicker.trim()) setShowGuideInput(false); }}
                            placeholder={t('brain.panel.tickerPlaceholder')}
                            ariaLabel={t('brain.panel.tickerAria')}
                            className="w-full min-w-0 rounded-full border border-gray-700 bg-surface-2 px-2 text-slate-200"
                        />
                        </div>
                    ) : (
                        <button
                            type="button"
                            onClick={() => { onClearKnowledge(); setShowGuideInput(true); }}
                            title={t('brain.panel.guideButtonTitle')}
                            aria-label={t('brain.panel.guideButtonAria')}
                            className="inline-flex min-h-11 min-w-11 shrink-0 items-center justify-center rounded-full border border-gray-700 bg-surface-2 px-2 min-[375px]:px-3 py-0.5 text-sm text-slate-300 hover:border-indigo-400 hover:text-slate-200"
                        >
                            {t('brain.panel.guideButton')}
                        </button>
                    )}
                    {reviewId ? (
                        <span className="inline-flex min-w-0 max-w-full items-center gap-1 rounded-full border border-indigo-500/40 bg-indigo-500/10 px-2 min-[375px]:px-3 py-0.5 text-sm text-indigo-200">
                            {t('brain.panel.review', { id: reviewId })}
                            <button type="button" aria-label={t('brain.panel.removeReviewAria')} onClick={() => setReviewId(undefined)} className="inline-flex min-h-11 min-w-11 items-center justify-center text-indigo-400 hover:text-indigo-200 sm:min-h-0 sm:min-w-0">×</button>
                        </span>
                    ) : null}
                    {viewing && (
                        viewingHref ? (
                            <Link
                                href={viewingHref}
                                onClick={closePanel}
                                data-testid="brain-page-context"
                                title={view?.kind === 'company' ? viewingText : echo?.company_name ?? viewingText}
                                className="inline-flex min-h-11 min-w-0 max-w-full items-center justify-center gap-1 rounded-full min-[480px]:max-w-28 sm:max-w-64 border border-indigo-500/40 bg-indigo-500/10 px-2 min-[375px]:px-3 py-0.5 text-sm text-indigo-200 hover:border-indigo-400 hover:text-indigo-200 sm:justify-start"
                            >
                                {viewingContent}
                            </Link>
                        ) : (
                            <span
                                data-testid="brain-page-context"
                                title={view?.kind === 'company' ? viewingText : echo?.company_name ?? viewingText}
                                className="inline-flex min-w-0 max-w-full items-center gap-1 truncate rounded-full min-[480px]:max-w-28 border border-indigo-500/40 bg-indigo-500/10 px-2 min-[375px]:px-3 py-0.5 text-sm text-indigo-200 sm:max-w-64"
                            >
                                {viewingContent}
                            </span>
                        )
                    )}
                    </>}
                </div>
                <div className="flex shrink-0 items-center gap-1">
                    {/* Biblioteca fuera del menú principal (2026-12-12): el
                        Cerebro es uno de sus accesos; enlace siempre visible
                        en la cabecera del panel, con la etiqueta del catálogo. */}
                    <Link
                        href="/knowledge"
                        onClick={preserveDraft ? undefined : closePanel}
                        target={preserveDraft ? '_blank' : undefined}
                        rel={preserveDraft ? 'noopener noreferrer' : undefined}
                        aria-label={preserveDraft ? t('brain.sourceSearch.openLibrary') : t('nav.items.knowledge')}
                        title={preserveDraft ? t('brain.sourceSearch.openLibrary') : t('nav.items.knowledge')}
                        className="inline-flex size-11 items-center justify-center rounded-md text-slate-400 transition-colors hover:bg-slate-800 hover:text-white"
                    >
                        <BookOpen aria-hidden="true" className="h-4 w-4" />
                    </Link>
                    <Button
                        variant="ghost"
                        size="icon"
                        onClick={() => setIsMaximized(!isMaximized)}
                        aria-label={isMaximized ? t('brain.panel.restoreAria') : t('brain.panel.maximizeAria')}
                        className="size-11 text-slate-400 hover:text-white"
                    >
                        {isMaximized ? <Minimize2 aria-hidden="true" className="h-4 w-4" /> : <Maximize2 aria-hidden="true" className="h-4 w-4" />}
                    </Button>
                    <Button
                        variant="ghost"
                        size="icon"
                        onClick={closePanel}
                        aria-label={t('brain.panel.closeAria')}
                        className="size-11 text-slate-400 hover:text-white"
                    >
                        <X aria-hidden="true" className="h-4 w-4" />
                    </Button>
                </div>
            </CardHeader>

            {readingSources ? <BrainSourceSearch draft={input} onBack={() => {
                setReadingSources(false);
                window.requestAnimationFrame(() => inputRef.current?.focus());
            }} /> : <>
            {/* Los filtros pueden crecer con el tamaño de texto; se desplazan sin tapar el pie. */}
            {knowledge && <div role="region" aria-label={t('brain.panel.library')} tabIndex={0} className="max-h-[35%] min-h-0 shrink overflow-y-auto overscroll-contain flex flex-col gap-2 border-b border-slate-700 p-3 text-sm focus-visible:outline focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-indigo-300">
                <div className="flex flex-wrap items-center justify-between gap-2"><span>{knowledge.scope === 'letters' ? (knowledge.documentTitle ? t('brain.panel.letterPrefix', { title: knowledge.documentTitle }) : t('brain.panel.letters')) : [t('brain.panel.library'), knowledge.documentTitle].filter(Boolean).join(': ')} · {t('brain.panel.doctrineNote')}</span><button type="button" className="min-h-11 text-indigo-300" onClick={() => onClearKnowledge()}>{t('brain.panel.backToChat')}</button></div>
                <label>{t('brain.panel.libraryTickerLabel')}<input aria-label={t('brain.panel.libraryTickerLabel')} autoCapitalize="characters" className="block min-h-11 w-full rounded border border-gray-700/80 bg-surface-2 p-2 text-base uppercase sm:text-sm" maxLength={32} onChange={e => setLibraryTicker(e.target.value)} placeholder={t('brain.panel.libraryTickerPlaceholder')} value={libraryTicker} /></label>
                <details><summary className="min-h-11 cursor-pointer py-2">{t('brain.panel.authorAnalysis')}</summary>
                {!!knowledge.authors?.length && <label>{t('brain.panel.authorLabel')}<select aria-label={t('brain.panel.authorLabel')} value={author} onChange={e => setAuthor(e.target.value)} className="block min-h-11 w-full rounded border border-gray-700/80 bg-surface-2 p-2 text-base sm:text-sm"><option value="">{t('brain.panel.allAuthors')}</option>{knowledge.authors.map(a => <option key={a} value={a}>{a}</option>)}</select></label>}
                <label className="flex min-h-11 items-center gap-2"><input type="checkbox" checked={analysis} onChange={e => setAnalysis(e.target.checked)} />{t('brain.panel.structuredAnalysis')}</label></details>
            </div>}
            <CardContent className={`flex-1 p-0 overflow-hidden relative ${knowledge ? 'min-h-[min(2.5rem,8%)]' : 'min-h-0'}`}>
                <div
                    ref={scrollRef}
                    role="log"
                    aria-live="polite"
                    aria-relevant="additions text"
                    aria-label={t('brain.panel.messagesAria')}
                    className={`h-full overflow-y-auto space-y-4 ${knowledge ? 'p-2 sm:p-4' : 'p-4'}`}
                >
                    {messages.map((m, i) => (
                        <BrainMessageBubble
                            key={i}
                            message={m}
                            index={i}
                            copied={copied === i}
                            copyFailed={copyFailed === i}
                            sourceRefs={sourceIndex.byMessage[i]}
                            sources={sourceIndex.entriesByMessage[i]}
                            sourceIds={sourceIndex.idsByMessage[i]}
                            onCopy={copyMessage}
                            onPanelAction={handlePanelAction}
                            onNavigate={closePanel}
                        />
                    ))}
                    {retryQuestion && !loading && !timedOut && !availabilityBlocksSend && (
                        <div className="flex justify-start">
                            <Button type="button" onClick={handleRetry} className="min-h-11">
                                {t('brain.panel.retry')}
                            </Button>
                        </div>
                    )}
                    {(messages.length === 1 || (messages.length > 1 && messages[messages.length - 1]?.role === 'assistant')) && !loading && !retryQuestion && (
                        <>
                        <div className="flex flex-wrap gap-2" aria-label={t('brain.panel.suggestedAria')}>
                            {/*
                                En pausa las sugerencias se desactivan con el
                                motivo (antes rellenaban el cuadro pero Enviar
                                seguía desactivado: prometían una acción
                                imposible). Al no añadirse burbuja de pausa,
                                messages sigue en 1 y las sugerencias sobreviven
                                al maximizar. En la ficha de una empresa, las
                                sugerencias son de esa empresa.
                            */}
                            {(messages.length > 1 ? FOLLOWUP_SUGGESTION_KEYS : knowledge ? LIBRARY_SUGGESTION_KEYS : view?.kind === 'company' && page?.ticker ? COMPANY_SUGGESTION_KEYS : BRAIN_SUGGESTION_KEYS).map((key) => ({ key, text: t(key, view?.kind === 'company' && page?.ticker ? { ticker: page.ticker.toUpperCase() } : undefined) })).map(({ key, text }) => (
                                <button
                                    key={key}
                                    type="button"
                                    disabled={loading || availabilityBlocksSend}
                                    title={availabilityBlocksSend ? availabilityReason : undefined}
                                    onClick={() => { setInput(text); void handleSend(text); inputRef.current?.focus(); }}
                                    className="inline-flex min-h-11 items-center rounded-full border border-slate-700 px-4 py-1.5 text-sm text-slate-200 hover:border-indigo-400 hover:text-indigo-200 disabled:opacity-50"
                                >
                                    {text}
                                </button>
                            ))}
                        </div>
                        </>
                    )}
                    {loading && (
                        <div className="flex justify-start">
                            <div className="flex items-start gap-2 max-w-[80%]">
                                <div className="w-6 h-6 rounded-full bg-indigo-600 flex items-center justify-center shrink-0">
                                    <Bot aria-hidden="true" className="h-3 w-3 text-white" />
                                </div>
                                <div role="status" aria-live="polite" className="p-3 rounded-lg bg-surface-2 border border-gray-700/70 rounded-tl-none">
                                    <div className="flex items-center gap-2">
                                        <Loader2 aria-hidden="true" className="h-4 w-4 shrink-0 animate-spin text-indigo-400" />
                                        {/* Texto visible con los segundos: antes solo
                                            había spinner (el texto era sr-only) y una
                                            espera de 65 s parecía un cuelgue. El contador
                                            va aria-hidden para no anunciar cada segundo;
                                            el lector de pantalla oye el texto estable. */}
                                        <span aria-hidden="true" className="text-sm text-slate-300">{knowledge && analysis ? t('brain.panel.preparingAnalysis') : t('brain.panel.writingElapsed', { seconds: elapsedSeconds })}</span>
                                        <span className="sr-only">{knowledge && analysis ? t('brain.panel.preparingAnalysis') : t('brain.panel.writing')}</span>
                                    </div>
                                    <Button type="button" variant="outline" size="sm" onClick={stopWaiting} className="mt-2 min-h-11">
                                        {t('brain.panel.stopWaiting')}
                                    </Button>
                                </div>
                            </div>
                        </div>
                    )}
                    {timedOut && !loading && lastQuestion && (
                        <div className="flex justify-start">
                            <div className="flex items-start gap-2 max-w-[80%]">
                                <div className="w-6 h-6 rounded-full bg-indigo-600 flex items-center justify-center shrink-0">
                                    <Bot aria-hidden="true" className="h-3 w-3 text-white" />
                                </div>
                                <div role="alert" className="p-3 rounded-lg bg-surface-2 border border-gray-700/70 rounded-tl-none">
                                    <p className="text-sm text-slate-200">{t('brain.panel.responseTimeout')}</p>
                                    <Button type="button" onClick={handleRetry} className="mt-2 min-h-11 bg-indigo-600 hover:bg-indigo-500">
                                        {t('brain.panel.retry')}
                                    </Button>
                                </div>
                            </div>
                        </div>
                    )}
                </div>
            </CardContent>

            <CardFooter className="shrink-0 flex-col gap-2 p-3 border-t border-gray-700/60 bg-surface-1">
                {/* Sin disponibilidad el panel lo dice aquí, en el pie: el
                    botón de envío queda deshabilitado Y con el motivo visible
                    (auditoría 6, hallazgo 2: antes parecía activo y estaba
                    muerto, sin explicación). El cartel informa de un bloqueo o de una lectura de estado
                    fallida. En degradado (A15: cuota de Go agotada con
                    respaldo disponible, el estado tras sembrar los breakers
                    de #8051) el aviso tambien se pinta: canStart es true y sin
                    cartel el usuario creia tener el Cerebro completo hasta leer
                    el fallback_notice de la respuesta. Los errores de
                    una respuesta ya enviada siguen saliendo como mensaje del
                    asistente (handleSend), como fijó producto el 17-nov-2026. */}
                {!loading && retiredSelection && (
                    <p role="status" className="w-full text-sm text-slate-200">
                        {t('brain.panel.expiredModel')}{' '}
                        <Link href="/settings/ia#chat-model" target="_blank" rel="noopener noreferrer" prefetch={false}
                              className="inline-flex min-h-11 items-center text-teal-300 underline underline-offset-2">
                            {t('brain.panel.changeModel')}
                        </Link>
                    </p>
                )}
                {!loading && (!availability.canStart || availability.status?.state === 'degraded') && (
                    <>
                        {/* Prioridad alta: el aviso de cuota se ve una vez y dentro del
                        panel; con prioridad baja lo ganaba un aviso de la ficha
                        tapado por el propio panel y no se veía ninguno. */}
                    <AiAvailabilityNotice availability={availability} dedupePriority={10} failFastQuota />
                        {knowledge && availability.status?.state === 'paused' ? <p className="w-full text-sm text-slate-300">{t('brain.panel.knowledgePausedNote')}</p> : null}
                        {offerSourceSearch ? (
                            <Button type="button" variant="outline" className="h-auto min-h-11 w-full whitespace-normal text-teal-300" onClick={() => setReadingSources(true)}>
                                <BookOpen aria-hidden="true" />{t('brain.panel.libraryAlternative')}
                            </Button>
                        ) : null}
                    </>
                )}
                <form
                    className="flex w-full gap-2"
                    onSubmit={(e) => { e.preventDefault(); handleSend(); }}
                >
                    <label htmlFor="global-brain-input" className="sr-only">
                        {t('brain.panel.inputLabel')}
                    </label>
                    {/* El modelo del chat general se elige en Ajustes > LLM,
                        no aquí: el pie del panel queda solo con el input
                        (producto, 17-nov-2026). */}
                    {knowledge ? <textarea
                        ref={inputRef as React.RefObject<HTMLTextAreaElement>}
                        id="global-brain-input"
                        value={input}
                        onChange={e => setInput(e.target.value)}
                        onKeyDown={e => { if (isSubmitShortcut(e.nativeEvent)) { e.preventDefault(); void handleSend(); } }}
                        minLength={3} maxLength={1200} rows={2}
                        placeholder={t('brain.panel.libraryPlaceholder')}
                        className="min-h-11 min-w-0 flex-1 rounded border border-gray-700/80 bg-surface-2 p-2 text-base sm:text-sm"
                    /> : <Input
                        ref={inputRef as React.RefObject<HTMLInputElement>}
                        id="global-brain-input"
                        value={input}
                        onChange={(e) => setInput(e.target.value)}
                        onKeyDown={(e) => { if (e.key === 'Enter' && !isImeKey(e.nativeEvent)) { e.preventDefault(); void handleSend(); } }}
                        maxLength={2000}
                        placeholder={guideTicker.trim() ? t('brain.panel.tickerQuestion', { ticker: guideTicker.trim().toUpperCase() }) : t('brain.panel.placeholder')}
                        className="min-h-11 bg-slate-950 border-slate-700 focus-visible:ring-indigo-500"
                    />}
                    <Button type="submit" size="icon" aria-label={sendDisabledReason ? `${t('brain.panel.sendAria')} — ${sendDisabledReason}` : t('brain.panel.sendAria')} title={sendDisabledReason ?? undefined} disabled={sendDisabled} aria-busy={loading} className="bg-indigo-600 hover:bg-indigo-500 disabled:bg-slate-700 disabled:text-gray-500 disabled:opacity-100 disabled:hover:bg-slate-700">
                        <Send aria-hidden="true" className="h-4 w-4" />
                    </Button>
                </form>
            </CardFooter>
            </>}
            </DialogPortalContainerProvider>
        </dialog>
        </MarkdownLoadingRegisterContext.Provider>
    );
    return panel;
}

/**
 * Contexto de la decisión de una respuesta del chat general, junto a la
 * respuesta que lo genera: qué vista se consultó (y si sus datos se
 * pudieron usar), confianza, riesgos y acciones propuestas. La confianza
 * solo se muestra cuando el backend la calculó (> 0): sin ella no hay
 * número, no un «0 %» inventado. Cada acción con destino es un enlace
 * real o un botón que ejecuta su acción; sin destino es texto con la
 * nota de que no hay acción directa.
 */
function BrainAnswerMeta({ message: m, onPanelAction, onNavigate }: {
    message: BrainMessage;
    onPanelAction: (action: PanelActionId) => void;
    onNavigate?: () => void;
}) {
    const t = useT();
    const locale = useLocale();
    const confidenceValue = typeof m.confidence === 'number' && m.confidence > 0 ? Math.min(1, m.confidence) : null;
    const hasActions = (m.proposedActions?.length ?? 0) > 0;
    // Riesgos repetidos (misma clase y texto) se dicen una vez: la sintesis
    // es la lista corta, no el volcado de cada herramienta.
    const risks = [...new Map((m.risks ?? []).map((risk) => [`${risk.kind}|${risk.detail.trim().toLowerCase()}`, risk])).values()];
    const toolTrace = m.toolTrace ?? [];
    if (m.viewUsed === undefined && confidenceValue === null && !hasActions && risks.length === 0 && toolTrace.length === 0) return null;
    const percent = confidenceValue === null
        ? null
        : new Intl.NumberFormat(locale === 'en' ? 'en-US' : 'es-ES', { style: 'percent', maximumFractionDigits: 0 }).format(confidenceValue);
    return (
        <div className="mt-3 space-y-2 border-t border-gray-700/70 pt-2">
            {m.viewUsed !== undefined ? (
                <p className="text-sm text-slate-300" data-testid="brain-answer-view-status">
                    {m.viewLabel
                        ? t(m.viewUsed ? 'brain.panel.viewDataUsedLabel' : 'brain.panel.viewDataUnavailableLabel', { label: m.viewLabel })
                        : t(m.viewUsed ? 'brain.panel.viewDataUsed' : 'brain.panel.viewDataUnavailable')}
                </p>
            ) : null}
            {percent ? (
                <p className="text-sm text-slate-300">{t('brain.panel.confidence', { percent })}
                    <span className="block text-xs text-slate-400">{t('brain.panel.confidenceNote')}</span>
                </p>
            ) : null}
            {risks.length > 0 ? (
                <div>
                    <p className="text-sm font-semibold text-gray-400">{t('brain.panel.risks')}</p>
                    <ul className="mt-1 list-disc space-y-1 pl-4">
                        {risks.map((risk, index) => (
                            <li key={`${risk.kind}-${index}`} className="text-sm text-slate-300">{risk.detail}</li>
                        ))}
                    </ul>
                </div>
            ) : null}
            {toolTrace.length > 0 ? (
                <details data-testid="brain-tool-trace">
                    <summary className="min-h-11 cursor-pointer text-sm font-semibold text-gray-400">
                        {t('brain.panel.toolTrace')} ({toolTrace.length})
                    </summary>
                    <ul className="mt-1 space-y-1">
                        {toolTrace.map((entry, index) => (
                            <li key={`${entry.tool}-${index}`} className="text-sm text-slate-300">
                                <span className="font-mono text-indigo-200">{entry.tool}</span>
                                {Object.keys(entry.arguments ?? {}).length > 0 ? (
                                    <span className="font-mono text-slate-400">
                                        {' '}({Object.entries(entry.arguments).map(([key, value]) => `${key}=${Array.isArray(value) ? value.join(', ') : String(value)}`).join(', ')})
                                    </span>
                                ) : null}
                                {entry.result ? (
                                    <span> — {t('brain.panel.toolTraceResult')}: {entry.result}</span>
                                ) : null}
                            </li>
                        ))}
                    </ul>
                </details>
            ) : null}
            {hasActions ? (
                <div>
                    <p className="text-sm font-semibold text-slate-200">{t('brain.panel.suggestedActions')}</p>
                    <ul className="mt-1 space-y-1">
                        {m.proposedActions?.map((action) => {
                            const panelAction = action.panelAction;
                            return (
                                <li key={action.label}>
                                    {isInternalHref(action.href) ? (
                                        <Link href={action.href} onClick={onNavigate} className="inline-flex min-h-11 items-center text-sm text-indigo-200 underline underline-offset-2 hover:text-indigo-200">
                                            {action.label}
                                        </Link>
                                    ) : panelAction ? (
                                        <button
                                            type="button"
                                            onClick={() => onPanelAction(panelAction)}
                                            className="inline-flex min-h-11 items-center text-sm text-indigo-200 underline underline-offset-2 hover:text-indigo-200"
                                        >
                                            {action.label}
                                        </button>
                                    ) : (
                                        <span className="text-sm text-slate-300">
                                            {action.label} <span className="text-slate-400">({t('brain.panel.noDirectAction')})</span>
                                        </span>
                                    )}
                                </li>
                            );
                        })}
                    </ul>
                </div>
            ) : null}
        </div>
    );
}

type SourceRef = { id: string; label: string; number: number };
function conversationCitations(messages: BrainMessage[], prefix: string) {
    // Fuentes POR RESPUESTA, deduplicadas y numeradas desde 1 en cada una.
    // Antes se acumulaban en toda la conversación: la segunda respuesta
    // citaba [7][8][9] y «Fuentes (9)» repetía las 6 de la primera
    // (capturas 2026-12-21).
    const entriesByMessage: (PortfolioChatCitation[] | undefined)[] = [];
    const idsByMessage: (string[] | undefined)[] = [];
    const byMessage = messages.map((message, messageIndex): SourceRef[] | undefined => {
        if (message.role !== 'assistant') return undefined;
        const indices = new Map<string, number>();
        const entries: PortfolioChatCitation[] = [];
        const ids: string[] = [];
        const refs = new Map<string, SourceRef>();
        for (const citation of sanitizePortfolioChatCitations(message.citations)) {
            const locator = citation.locator;
            const stable = locator && !/:(?:null|undefined|none)?$/i.test(locator);
            const documentKey = citation.document.trim().toLowerCase().replace(/\s+/g, ' ');
            const urlKey = citation.url ? citation.url.replace(/([?&])(chunk|index)=[^&#]*/g, '$1').replace(/[?&]$/, '') : null;
            const key = stable ? JSON.stringify(urlKey ? ['url', urlKey, documentKey] : ['doc', locator.split(':', 1)[0], documentKey]) : null;
            let index = key ? indices.get(key) : undefined;
            if (index === undefined) {
                index = entries.length;
                entries.push(citation);
                ids.push(`${prefix}-m${messageIndex}-source-${index + 1}`);
                if (key) indices.set(key, index);
            }
            const id = ids[index];
            refs.set(id, { id, label: citation.document, number: index + 1 });
        }
        entriesByMessage[messageIndex] = entries.length ? entries : undefined;
        idsByMessage[messageIndex] = ids.length ? ids : undefined;
        return refs.size ? [...refs.values()] : undefined;
    });
    return { byMessage, entriesByMessage, idsByMessage };
}

function hasVisibleAssistantReply(message: BrainMessage): boolean {
    return Boolean(message.content.trim() || message.guide || message.library || message.experts?.length ||
        message.citations?.length || message.proposedActions?.length);
}

/**
 * Un mensaje del chat. Memoizado: teclear en el campo de mensaje cambia el
 * estado del panel en cada pulsación, y antes eso volvía a parsear y pintar
 * el markdown de TODAS las respuestas (30 mensajes ≈ 95 ms por tecla en el
 * banco). Ahora solo se repinta el mensaje que cambia (p. ej. «Copiado»).
 */
const BrainMessageBubble = memo(function BrainMessageBubble({ message: m, index: i, copied, copyFailed, sourceRefs, sources, sourceIds, onCopy, onPanelAction, onNavigate }: {
    message: BrainMessage;
    index: number;
    copied: boolean;
    copyFailed: boolean;
    sourceRefs?: SourceRef[];
    sources?: PortfolioChatCitation[];
    sourceIds?: string[];
    onCopy: (index: number, content: string) => Promise<void>;
    onPanelAction: (action: PanelActionId) => void;
    onNavigate?: () => void;
}) {
    const t = useT();
    // Un mensaje del asistente sin texto no se dibuja: antes se veía como
    // una burbuja oscura vacía (auditoría 6, hallazgo 2). Solo se salta
    // cuando no hay nada que mostrar (ni texto, ni guía, ni biblioteca, ni
    // expertos, ni citas, ni acciones).
    if (m.role === 'assistant' && !hasVisibleAssistantReply(m)) return null;
    return (
        <div className={`flex ${m.role === 'user' ? 'justify-end' : 'justify-start'}`}>
            <div className={`flex items-start gap-2 max-w-[90%] ${m.role === 'user' ? 'flex-row-reverse' : ''}`}>
                <div className={`w-6 h-6 rounded-full flex items-center justify-center shrink-0 ${m.role === 'user' ? 'bg-blue-600' : 'bg-indigo-600'}`}>
                    {m.role === 'user' ? <User aria-hidden="true" className="h-3 w-3 text-white" /> : <Bot aria-hidden="true" className="h-3 w-3 text-white" />}
                </div>
                {/* min-w-0 + overflow-wrap:anywhere: un enlace o token largo se parte en
                    líneas en vez de quedar oculto por el overflow-hidden de la burbuja
                    (a 390 px se perdía media URL); los bloques de código se desplazan
                    dentro de la burbuja, como en ThesisMarkdown. */}
                <div className={`min-w-0 p-3 rounded-lg text-sm overflow-hidden [overflow-wrap:anywhere] [&_pre]:max-w-full [&_pre]:overflow-x-auto ${m.role === 'user'
                    ? 'bg-indigo-600 text-white rounded-tr-none'
                    : 'bg-surface-2 text-slate-200 border border-gray-700/70 rounded-tl-none'
                    }`}>
                    {m.role === 'assistant' && m.library ? (
                        <BrainLibraryAnswer result={m.library} />
                    ) : m.role === 'assistant' && m.guide ? (
                        <BrainGuideAnswer result={m.guide} />
                    ) : m.role === 'assistant' ? (
                        <div className="max-w-none text-sm leading-6 text-slate-200">
                            <BrainAnswerMarkdown content={m.content} />
                            <BrainExpertTeam experts={m.experts} timedOut={m.expertsTimedOut} summary={m.expertSummary} />
                        </div>
                    ) : (
                        <span className="whitespace-pre-wrap break-words">{m.content}</span>
                    )}
                    {m.role === 'assistant' && sourceRefs ? (
                        <nav aria-label={t('brain.sources.aria')} className="mt-2 text-sm">
                            <span>{t('brain.sources.aria')}</span>
                            <ul className="flex flex-wrap gap-1">
                                {sourceRefs.map((source) => (
                                    <li key={source.id} className="min-w-0">
                                        <a href={`#${source.id}`} aria-label={t('brain.sources.reference', { number: source.number, document: source.label })} className="inline-flex min-h-11 min-w-11 items-center justify-center text-indigo-300 underline" onClick={(event) => {
                                            const target = document.getElementById(source.id);
                                            if (!target) return;
                                            event.preventDefault();
                                            target.focus();
                                        }}>[{source.number}]</a>
                                    </li>
                                ))}
                            </ul>
                        </nav>
                    ) : null}
                    {m.role === 'assistant' && sources ? (
                        <BrainSources citations={sources} entryIds={sourceIds} />
                    ) : null}
                    {m.role === 'assistant' && !m.guide && !m.library && !m.failed && i > 0 && !sourceRefs ? (
                        <p className="mt-2 text-sm text-slate-400">{t('brain.guide.noSources')}</p>
                    ) : null}
                    {m.role === 'assistant' && (
                        <BrainAnswerMeta message={m} onPanelAction={onPanelAction} onNavigate={onNavigate} />
                    )}
                    {m.role === 'assistant' && i > 0 && (
                        <button
                            type="button"
                            onClick={() => void onCopy(i, m.content)}
                            className="mt-2 block min-h-11 min-w-11 px-1 text-left text-sm text-indigo-200 hover:text-indigo-200"
                        >
                            {copied ? t('brain.panel.copied') : copyFailed ? <span role="alert">{t('brain.panel.copyFailed')}</span> : t('brain.panel.copy')}
                        </button>
                    )}
                </div>
            </div>
        </div>
    );
});
