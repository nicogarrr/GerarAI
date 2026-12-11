'use client';
import { useAiAvailability } from '@/components/ai/AiAvailabilityNotice';
import { readBrainChatModel } from '@/lib/brain/chat-model';
import { TickerSearchInput } from '@/components/search/TickerSearchInput';

import { memo, useCallback, useState, useRef, useEffect, type ComponentProps } from 'react';
import { usePathname } from 'next/navigation';
import Link from 'next/link';
import { Button } from '@/components/ui/button';
import { CardContent, CardHeader, CardTitle, CardFooter } from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { X, Send, User, Bot, Loader2, Maximize2, Minimize2, Eye } from 'lucide-react';
import { BrainGlassesIcon } from '@/components/brain/BrainGlassesIcon';
import { DialogPortalContainerProvider } from '@/hooks/useDialogPortalContainer';
import { useT, useLocale } from '@/lib/i18n/client';
import { chatWithPortfolio } from '@/lib/actions/brain.actions';
import { askResearchAssistantAction } from '@/lib/research/assistant-actions';
import type { AssistantResponse } from '@/lib/research/assistant-contract';
import { brainHandoffContext, type OpenBrainDetail, type KnowledgeBrainContext } from '@/lib/brain/open-brain';
import { brainPageContext } from '@/lib/brain/page-context';
import { BrainGuideAnswer } from './BrainGuideAnswer';
import dynamic from 'next/dynamic';

// react-markdown (con micromark/mdast, ~110 kB sin comprimir) solo hace falta
// cuando el Cerebro pinta una respuesta. Importado estático viajaba en el
// layout autenticado, es decir, en la carga inicial de TODAS las páginas,
// aunque el panel esté cerrado. Se carga al abrir el panel (ver efecto abajo).
const ReactMarkdown = dynamic(() => import('react-markdown'), {
    loading: () => <span className="block h-4 w-2/3 animate-pulse rounded bg-slate-700/60" aria-hidden="true" />,
});
import type { PortfolioChatCitation } from '@/lib/chat/citations';
import type { ExpertName, ExpertSummary } from '@/lib/chat/expert-team';
import { BrainExpertTeam } from './BrainExpertTeam';
import { BrainSources } from './BrainSources';
import { askKnowledgeResult, type LibraryAnswer } from '@/lib/actions/knowledge-chat.actions';
import { isDoctrineLibraryQuestion } from '@/lib/brain/doctrine-route';
import { resolveProposedActions, isInternalHref, type PanelActionId, type ProposedActionItem } from '@/lib/brain/proposed-actions';
import { analysisLabels, analysisToText, isSubmitShortcut } from '@/lib/knowledge/analysis';

/** Preguntas sugeridas en el idioma elegido (en español, las de BRAIN_SUGGESTED_QUESTIONS / SUGGESTED_QUESTIONS). */
const BRAIN_SUGGESTION_KEYS = ['brain.suggested.general.q1', 'brain.suggested.general.q2', 'brain.suggested.general.q3', 'brain.suggested.general.q4'] as const;
const LIBRARY_SUGGESTION_KEYS = ['brain.suggested.library.q1', 'brain.suggested.library.q2', 'brain.suggested.library.q3', 'brain.suggested.library.q4'] as const;

// Timeout de espera sin contenido (auditoría 7, hallazgo 9): la primera
// respuesta llega en ~3 s, pero la segunda se quedó en "escribiendo" más
// de 45 s. Sin ningún token no hay forma de saber si sigue llegando algo:
// a los 30 s el panel lo dice y ofrece reintentar. El análisis de doctrina
// avisa de que puede tardar hasta 90 s, así que ahí el plazo es 120 s.
// Solo estado de espera del frontend: no toca el motor, los flags ni el
// streaming del backend.
const BRAIN_RESPONSE_TIMEOUT_MS = 30_000;
const BRAIN_ANALYSIS_TIMEOUT_MS = 120_000;

const BrainLibraryAnswer = dynamic(() => import('./BrainLibraryAnswer').then(m => m.BrainLibraryAnswer));

export interface BrainMessage {
    role: 'user' | 'assistant';
    content: string;
    citations?: PortfolioChatCitation[];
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
}

export interface GlobalBrainPanelProps {
    userId: string;
    knowledge: KnowledgeBrainContext | null;
    /** Handoff de apertura (evento gerarai:open-brain o sessionStorage): el
        shell lo recibe siempre montado y lo pasa con un contador para que el
        panel lo aplique aunque llegue con el panel ya abierto. */
    openDetail: { detail: OpenBrainDetail | null; seq: number } | null;
    messages: BrainMessage[];
    setMessages: React.Dispatch<React.SetStateAction<BrainMessage[]>>;
    onClose: () => void;
    onClearKnowledge: () => void;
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
 * Cada pregunta lleva el contexto de página explícito (pastilla "Viendo X");
 * el eco que devuelve el servidor (IDs resueltos y permisos aplicados allí)
 * manda sobre la etiqueta local. Solo lectura.
 */
export function GlobalBrainPanel({ userId, knowledge, openDetail, messages, setMessages, onClose, onClearKnowledge }: GlobalBrainPanelProps) {
    const t = useT();
    const locale = useLocale();
    const pathname = usePathname();
    const page = brainPageContext(pathname, locale);
    // El panel solo se monta al abrirlo (chunk diferido desde GlobalBrain):
    // precarga el renderizador de markdown nada más montar, antes de que
    // llegue la primera respuesta, para que no se note la carga diferida.
    useEffect(() => {
        void import('react-markdown');
    }, []);
    const [isMaximized, setIsMaximized] = useState(false);
    // Preferencia editada en Ajustes > LLM (local del navegador); se lee al abrir el panel.
    const [chatModel] = useState<'' | 'hy4-flash-free'>(() => readBrainChatModel(globalThis.localStorage));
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

    const [echo, setEcho] = useState<ContextEcho | null>(null);
    const [input, setInput] = useState(() => openDetail?.detail?.question?.slice(0, 2000) ?? '');
    const [loading, setLoading] = useState(false);
    // Estado de timeout de espera (ver constantes de arriba): la última
    // pregunta enviada, para reenviarla tal cual con el botón de reintento.
    const [timedOut, setTimedOut] = useState(false);
    const [lastQuestion, setLastQuestion] = useState<string | null>(null);
    const [retrySeq, setRetrySeq] = useState(0);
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
    const closePanel = () => dialogRef.current?.close();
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
    }, []);
    // Handoffs de apertura: el shell (GlobalBrain) los recibe siempre montado
    // y pasa el detalle con un contador; cada apertura sustituye el anclaje
    // anterior, incluso sin review_id.
    const appliedSeqRef = useRef(openDetail?.seq ?? 0);
    useEffect(() => {
        if (!openDetail || openDetail.seq === appliedSeqRef.current) return;
        appliedSeqRef.current = openDetail.seq;
        const context = brainHandoffContext(openDetail.detail);
        setAuthor('');
        setAnalysis(false);
        setGuideTicker(context.ticker);
        setReviewId(context.reviewId);
        if (openDetail.detail?.question) setInput(openDetail.detail.question.slice(0, 2000));
    }, [openDetail]);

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
        setGuideTicker('');
        setReviewId(undefined);
        setAuthor('');
        setAnalysis(false);
        setLibraryTicker(knowledge?.ticker ?? '');
    }

    // La pastilla "Viendo X": el eco del servidor manda sobre la etiqueta local.
    const viewing = knowledge?.documentTitle ?? echo?.label ?? page?.label ?? null;
    // Y la pastilla NAVEGA: si el eco resolvió un ticker va a su ficha; si no,
    // a la página que el cliente está viendo (la pastilla deja de ser texto muerto).
    const viewingHref = echo?.ticker
        ? `/research/${encodeURIComponent(echo.ticker)}`
        : page?.path ?? null;
    // En móvil la pastilla muestra solo un ojo y la etiqueta (sin el "Viendo"),
    // para que la cabecera quepa en una fila; el texto completo queda para
    // lectores de pantalla y en el title. En escritorio se ve como siempre.
    const viewingText = viewing ? t('brain.panel.viewing', { label: viewing }) : undefined;
    const viewingContent = viewing ? (
        <>
            <Eye aria-hidden="true" className="h-3.5 w-3.5 shrink-0 sm:hidden" />
            <span aria-hidden="true" className="min-w-0 truncate sm:hidden">{viewing}</span>
            <span className="sr-only sm:not-sr-only sm:whitespace-nowrap">{viewingText}</span>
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

    // Al cambiar de página el eco viejo deja de ser válido: vuelve la etiqueta
    // local. Ajuste durante el render (reset al cambiar un valor), no efecto.
    const [prevPathname, setPrevPathname] = useState(pathname);
    if (prevPathname !== pathname) {
        setPrevPathname(pathname);
        setEcho(null);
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
        if (!dialog.open) dialog.showModal();
        inputRef.current?.focus();
        return () => {
            dialog.removeEventListener('close', onNativeClose);
            if (dialog.open) dialog.close();
        };
    }, []);

    const availability = useAiAvailability(knowledge ? 'analysis' : 'chat');

    // Consulta al RAG de doctrina: la comparten el modo biblioteca (knowledge)
    // y el enrutado de preguntas "de biblioteca" del chat general.
    async function askLibrary(userMsg: string, scope: 'letters' | 'library', docAuthor: string, mode: 'respuesta' | 'analisis', documentId?: number, ticker?: string) {
        try {
            const outcome = await askKnowledgeResult(userMsg, scope, docAuthor, mode, page, documentId, ticker);
            if (!outcome.ok) {
                setMessages(prev => [...prev, { role: 'assistant', content: outcome.message }]);
                return;
            }
            const result = outcome.answer;
            const text = result.analysis ? analysisToText(result.analysis, analysisLabels(t)) : (result.answers ?? []).map(a => `${a.text ?? ''}\n«${a.citation.quote}» (${a.citation.author ?? t('brain.library.unregisteredAuthor')} · ${a.citation.title}${a.citation.page_number !== null ? ` · ${t('brain.library.pageN', { n: a.citation.page_number })}` : ''} · ${t('brain.library.chunkN', { n: a.citation.chunk_index + 1 })}${a.citation.publication_date ? ` · ${a.citation.publication_date}` : ''})`).join('\n\n');
            setMessages(prev => [...prev, { role: 'assistant', content: text || result.message || t('brain.panel.noLibraryData'), library: result }]);
        } catch (error) {
            const expired = typeof error === 'object' && error !== null && 'statusCode' in error && error.statusCode === 401;
            const message = expired ? t('brain.panel.sessionExpired') : error instanceof Error && /sesión|sesi[oó]n|401/i.test(error.message) ? error.message : t('brain.panel.libraryError');
            setMessages(prev => [...prev, { role: 'assistant', content: message }]);
        } finally { setLoading(false); }
    }

    async function handleSend() {
        if (!input.trim() || loading || !availability.canStart) return;
        if (!await availability.refresh()) return;

        const userMsg = input.trim();
        setLastQuestion(userMsg);
        const history = messages.map(({ role, content }) => ({ role, content }));
        setMessages(prev => [...prev, { role: 'user', content: userMsg }]);
        // No borres lo que el usuario haya editado durante la comprobación.
        setInput(current => current === input ? '' : current);
        setLoading(true);
        setTimedOut(false);

        if (knowledge) {
            await askLibrary(userMsg, knowledge.scope, author, analysis ? 'analisis' : 'respuesta', knowledge.documentId, libraryTicker.trim() || undefined);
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
                if (result.context) setEcho(result.context);
                setMessages(prev => [...prev, {
                    role: 'assistant',
                    content: result.answer?.trim() ? result.answer : t('brain.panel.guideEmpty', { ticker: cleanTicker }),
                    guide: result,
                }]);
            } catch {
                setMessages(prev => [...prev, { role: 'assistant', content: t('brain.panel.guideError') }]);
            } finally {
                setLoading(false);
            }
            return;
        }
        // Pregunta "de biblioteca" sin contexto de doctrina ni guía de ticker:
        // va al RAG de doctrina con citas (autor, carta, página), no al chat
        // general, que la respondía desde otros datos (informe QA 5-dic).
        // Doctrina + cartera o + ticker sigue en el chat general (ruta mixta
        // o de empresa), que la biblioteca no puede reproducir.
        if (isDoctrineLibraryQuestion(userMsg)) {
            await askLibrary(userMsg, 'library', '', 'respuesta');
            return;
        }
        try {
            const result = chatModel
                ? await chatWithPortfolio(userMsg, userId, page, history, chatModel)
                : await chatWithPortfolio(userMsg, userId, page, history);
            if (result.context) setEcho(result.context);
            if (result.success) {
                setMessages(prev => [...prev, { role: 'assistant', content: result.message, citations: result.citations, experts: result.experts, expertsTimedOut: result.expertsTimedOut, expertSummary: result.expertSummary, proposedActions: resolveProposedActions(result.proposedActions ?? [], result.proposedActionTargets), confidence: result.confidence ?? null }]);
            } else {
                setMessages(prev => [...prev, { role: 'assistant', content: result.message || t('brain.panel.unknownError') }]);
            }
        } catch {
            setMessages(prev => [...prev, { role: 'assistant', content: t('brain.panel.responseError') }]);
        } finally {
            setLoading(false);
        }
    }

    // Reintento tras el timeout: repone la última pregunta en el input y la
    // reenvía en el siguiente pintado. handleSend lee el estado `input`, así
    // que el envío no puede ir en el mismo tick que el setInput: va por
    // retrySeq y una ref al handleSend vigente (sin ella el efecto
    // dependería de una función nueva en cada render).
    const handleSendRef = useRef(handleSend);
    useEffect(() => { handleSendRef.current = handleSend; });
    useEffect(() => {
        if (retrySeq === 0) return;
        void handleSendRef.current();
    }, [retrySeq]);
    const handleRetry = useCallback(() => {
        if (!lastQuestion || loading) return;
        setTimedOut(false);
        setInput(lastQuestion);
        setRetrySeq(seq => seq + 1);
    }, [lastQuestion, loading]);

    // Panel: lateral derecho a toda altura en escritorio; hoja sobre la
    // BottomNav en móvil. En escritorio el drawer era de 420 px y tapaba el
    // contenido (auditoría 8, hallazgo 7): 560 px desde md y 640 px desde
    // lg; en móvil sigue siendo hoja a todo el ancho (inset-x-2).
    const panel = (
        <dialog
            ref={setDialogRef}
            aria-labelledby="global-brain-title"
            aria-busy={loading}
            className={`[&_[data-slot=popover-content]]:min-w-56 fixed z-50 m-0 h-auto w-auto max-h-none max-w-none open:flex flex-col rounded-lg border border-indigo-500/30 p-0 text-card-foreground shadow-2xl transition-all duration-300 motion-reduce:transition-none [&:modal]:overscroll-contain backdrop:bg-transparent backdrop:overflow-hidden backdrop:overscroll-contain ${isMaximized
            ? // Maximizado el panel cubre casi toda la pantalla: fondo sólido,
              // sin transparencia; con /95 la barra inferior se veía detrás
              // del campo de texto (informe UX 29-oct, punto 9).
              'top-4 bottom-4 left-4 right-4 w-auto h-auto bg-surface-1'
            : 'inset-x-2 bottom-[calc(7rem+env(safe-area-inset-bottom))] top-20 bg-surface-1/95 backdrop-blur-md md:inset-x-auto md:top-0 md:bottom-0 md:right-0 md:w-[560px] md:h-dvh md:rounded-none md:border-y-0 md:border-r-0 lg:w-[640px]'
            }`}
        >
            <DialogPortalContainerProvider value={portalContainer}>
            {/* Móvil (<sm): una sola fila de 60 px con áreas táctiles de 44 px; el
                título y la pastilla "Viendo" se abrevian a la vista pero conservan
                el texto completo para lectores de pantalla. Con selector abierto se reserva su ancho y
                se ajustan los espacios sin recortar las etiquetas. */}
            <CardHeader className="shrink-0 gap-1 space-y-0 px-2 py-2 sm:gap-0 sm:space-y-1.5 sm:p-4 border-b border-indigo-500/20 flex flex-row items-center justify-between bg-indigo-900/20">
                <div className="flex min-w-0 flex-1 flex-nowrap items-center gap-1 sm:flex-initial sm:flex-wrap sm:gap-2">
                    <BrainGlassesIcon className="h-9 w-9 shrink-0 object-contain" />
                    <CardTitle as="h2" id="global-brain-title" className="shrink-0 text-sm font-medium">
                        <span aria-hidden="true" className="sm:hidden">{t('brain.panel.titleShort')}</span>
                        <span className="sr-only sm:not-sr-only sm:whitespace-nowrap">{t('brain.panel.title')}</span>
                    </CardTitle>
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
                            className="inline-flex min-h-11 min-w-11 shrink-0 items-center justify-center rounded-full border border-gray-700 bg-surface-2 px-2 py-0.5 text-xs text-slate-400 hover:border-indigo-400 hover:text-slate-200"
                        >
                            {t('brain.panel.guideButton')}
                        </button>
                    )}
                    {reviewId ? (
                        <span className="inline-flex items-center gap-1 rounded-full border border-indigo-500/40 bg-indigo-500/10 px-2 py-0.5 text-xs text-indigo-300">
                            {t('brain.panel.review', { id: reviewId })}
                            <button type="button" aria-label={t('brain.panel.removeReviewAria')} onClick={() => setReviewId(undefined)} className="inline-flex min-h-11 min-w-11 items-center justify-center text-indigo-400 hover:text-indigo-200 sm:min-h-0 sm:min-w-0">×</button>
                        </span>
                    ) : null}
                    {viewing && (
                        viewingHref ? (
                            <Link
                                href={viewingHref}
                                data-testid="brain-page-context"
                                title={echo?.company_name ?? viewingText}
                                className="inline-flex min-h-11 min-w-11 shrink-0 items-center justify-center gap-1 max-w-32 truncate rounded-full border border-indigo-500/40 bg-indigo-500/10 px-2 py-0.5 text-xs text-indigo-300 hover:border-indigo-400 hover:text-indigo-200 sm:justify-start"
                            >
                                {viewingContent}
                            </Link>
                        ) : (
                            <span
                                data-testid="brain-page-context"
                                title={echo?.company_name ?? viewingText}
                                className="inline-flex min-w-0 shrink items-center gap-1 max-w-32 truncate rounded-full border border-indigo-500/40 bg-indigo-500/10 px-2 py-0.5 text-xs text-indigo-300 sm:block"
                            >
                                {viewingContent}
                            </span>
                        )
                    )}
                </div>
                <div className="flex shrink-0 items-center gap-1">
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

            {knowledge && <div className="shrink-0 flex flex-col gap-2 border-b border-slate-700 p-3 text-sm">
                <div className="flex flex-wrap items-center justify-between gap-2"><span>{knowledge.documentTitle ? t('brain.panel.letterPrefix', { title: knowledge.documentTitle }) : knowledge.scope === 'letters' ? t('brain.panel.letters') : t('brain.panel.library')} · {t('brain.panel.doctrineNote')}</span><button type="button" className="min-h-11 text-indigo-300" onClick={() => onClearKnowledge()}>{t('brain.panel.backToChat')}</button></div>
                <label>{t('brain.panel.libraryTickerLabel')}<input aria-label={t('brain.panel.libraryTickerLabel')} autoCapitalize="characters" className="block min-h-11 w-full rounded border border-gray-700/80 bg-surface-2 p-2 uppercase" maxLength={32} onChange={e => setLibraryTicker(e.target.value)} placeholder={t('brain.panel.libraryTickerPlaceholder')} value={libraryTicker} /></label>
                <details><summary className="min-h-11 cursor-pointer py-2">{t('brain.panel.authorAnalysis')}</summary>
                {!!knowledge.authors?.length && <label>{t('brain.panel.authorLabel')}<select aria-label={t('brain.panel.authorLabel')} value={author} onChange={e => setAuthor(e.target.value)} className="block min-h-11 w-full rounded border border-gray-700/80 bg-surface-2 p-2"><option value="">{t('brain.panel.allAuthors')}</option>{knowledge.authors.map(a => <option key={a} value={a}>{a}</option>)}</select></label>}
                <label className="flex min-h-11 items-center gap-2"><input type="checkbox" checked={analysis} onChange={e => setAnalysis(e.target.checked)} />{t('brain.panel.structuredAnalysis')}</label></details>
            </div>}
            <CardContent className="min-h-0 flex-1 p-0 overflow-hidden relative">
                <div
                    ref={scrollRef}
                    role="log"
                    aria-live="polite"
                    aria-relevant="additions text"
                    aria-label={t('brain.panel.messagesAria')}
                    className="h-full overflow-y-auto p-4 space-y-4"
                >
                    {messages.map((m, i) => (
                        <BrainMessageBubble
                            key={i}
                            message={m}
                            index={i}
                            copied={copied === i}
                            copyFailed={copyFailed === i}
                            onCopy={copyMessage}
                            onPanelAction={handlePanelAction}
                        />
                    ))}
                    {messages.length === 1 && !loading && (
                        <div className="flex flex-wrap gap-2" aria-label={t('brain.panel.suggestedAria')}>
                            {(knowledge ? LIBRARY_SUGGESTION_KEYS : BRAIN_SUGGESTION_KEYS).map((key) => t(key)).map((text) => (
                                <button
                                    key={text}
                                    type="button"
                                    onClick={() => { setInput(text); inputRef.current?.focus(); }}
                                    className="inline-flex min-h-11 items-center rounded-full border border-slate-700 px-3 py-1 text-xs text-slate-300 hover:border-indigo-400 hover:text-indigo-200"
                                >
                                    {text}
                                </button>
                            ))}
                        </div>
                    )}
                    {loading && (
                        <div className="flex justify-start">
                            <div className="flex items-start gap-2 max-w-[80%]">
                                <div className="w-6 h-6 rounded-full bg-indigo-600 flex items-center justify-center shrink-0">
                                    <Bot aria-hidden="true" className="h-3 w-3 text-white" />
                                </div>
                                <div role="status" aria-live="polite" className="p-3 rounded-lg bg-surface-2 border border-gray-700/70 rounded-tl-none">
                                    <Loader2 aria-hidden="true" className="h-4 w-4 animate-spin text-indigo-400" />
                                    <span className="sr-only">{knowledge && analysis ? t('brain.panel.preparingAnalysis') : t('brain.panel.writing')}</span>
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

            <CardFooter className="shrink-0 flex-col gap-2 p-3 border-t border-gray-700/60 bg-surface-2/60">
                {/* Sin cartel de disponibilidad en el panel: si el envío
                    falla, el error sale en el propio mensaje de respuesta
                    (handleSend), no como aviso fijo (producto, 17-nov-2026).
                    El hook sigue gateando el botón de enviar. */}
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
                        onKeyDown={e => { if (isSubmitShortcut(e)) { e.preventDefault(); void handleSend(); } }}
                        minLength={3} maxLength={1200} rows={2}
                        placeholder={t('brain.panel.libraryPlaceholder')}
                        className="min-h-11 min-w-0 flex-1 rounded border border-gray-700/80 bg-surface-2 p-2"
                    /> : <Input
                        ref={inputRef as React.RefObject<HTMLInputElement>}
                        id="global-brain-input"
                        value={input}
                        onChange={(e) => setInput(e.target.value)}
                        maxLength={2000}
                        placeholder={guideTicker.trim() ? t('brain.panel.tickerQuestion', { ticker: guideTicker.trim().toUpperCase() }) : t('brain.panel.placeholder')}
                        className="min-h-11 bg-slate-950 border-slate-700 focus-visible:ring-indigo-500"
                    />}
                    <Button type="submit" size="icon" aria-label={t('brain.panel.sendAria')} disabled={loading || !availability.canStart || !input.trim() || (!!knowledge && (input.trim().length < 3 || input.trim().length > 1200))} aria-busy={loading} className="bg-indigo-600 hover:bg-indigo-500">
                        <Send aria-hidden="true" className="h-4 w-4" />
                    </Button>
                </form>
            </CardFooter>
            </DialogPortalContainerProvider>
        </dialog>
    );
    return panel;
}

// Elementos del markdown de las respuestas, fijos a nivel de módulo: un objeto
// nuevo en cada render obligaba a react-markdown a rehacer todo el árbol.
const MARKDOWN_COMPONENTS: ComponentProps<typeof ReactMarkdown>['components'] = {
    h3: ({ node, ...props }) => <h3 className="text-base font-bold text-indigo-300 mt-2 mb-1" {...props} />,
    ul: ({ node, ...props }) => <ul className="list-disc pl-4 space-y-1" {...props} />,
    li: ({ node, ...props }) => <li className="text-slate-300" {...props} />,
    strong: ({ node, ...props }) => <strong className="font-semibold text-white bg-indigo-500/10 px-1 rounded" {...props} />,
    // Los enlaces de la respuesta son navegación real: las rutas
    // internas (/research/ASTS, /portfolio…) abren con next/link
    // sin recargar la app; las externas abren en pestaña nueva.
    a: ({ node, href, children, ...props }) =>
        href && href.startsWith('/') ? (
            <Link href={href} className="text-indigo-300 underline underline-offset-2 hover:text-indigo-200">
                {children}
            </Link>
        ) : (
            <a href={href} target="_blank" rel="noopener noreferrer" className="text-indigo-300 underline underline-offset-2 hover:text-indigo-200" {...props}>
                {children}
            </a>
        ),
};

/**
 * Confianza y acciones propuestas de una respuesta del chat general, junto
 * a la respuesta que las genera. La confianza solo se muestra cuando el
 * backend la calculó (> 0): sin ella no hay número, no un «0 %» inventado.
 * Cada acción con destino es un enlace real o un botón que ejecuta su
 * acción; sin destino es texto con la nota de que no hay acción directa.
 */
function BrainAnswerMeta({ message: m, onPanelAction }: {
    message: BrainMessage;
    onPanelAction: (action: PanelActionId) => void;
}) {
    const t = useT();
    const locale = useLocale();
    const confidenceValue = typeof m.confidence === 'number' && m.confidence > 0 ? m.confidence : null;
    const hasActions = (m.proposedActions?.length ?? 0) > 0;
    if (confidenceValue === null && !hasActions) return null;
    const percent = confidenceValue === null
        ? null
        : new Intl.NumberFormat(locale === 'en' ? 'en-US' : 'es-ES', { style: 'percent', maximumFractionDigits: 0 }).format(confidenceValue);
    return (
        <div className="mt-3 space-y-2 border-t border-gray-700/70 pt-2">
            {percent ? (
                <p className="text-xs text-slate-400">{t('brain.panel.confidence', { percent })}</p>
            ) : null}
            {hasActions ? (
                <div>
                    <p className="text-xs font-semibold text-slate-300">{t('brain.panel.suggestedActions')}</p>
                    <ul className="mt-1 space-y-1">
                        {m.proposedActions?.map((action) => {
                            const panelAction = action.panelAction;
                            return (
                                <li key={action.label}>
                                    {isInternalHref(action.href) ? (
                                        <Link href={action.href} className="inline-flex min-h-11 items-center text-xs text-indigo-300 underline underline-offset-2 hover:text-indigo-200">
                                            {action.label}
                                        </Link>
                                    ) : panelAction ? (
                                        <button
                                            type="button"
                                            onClick={() => onPanelAction(panelAction)}
                                            className="inline-flex min-h-11 items-center text-xs text-indigo-300 underline underline-offset-2 hover:text-indigo-200"
                                        >
                                            {action.label}
                                        </button>
                                    ) : (
                                        <span className="text-xs text-slate-400">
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

/**
 * Un mensaje del chat. Memoizado: teclear en el campo de mensaje cambia el
 * estado del panel en cada pulsación, y antes eso volvía a parsear y pintar
 * el markdown de TODAS las respuestas (30 mensajes ≈ 95 ms por tecla en el
 * banco). Ahora solo se repinta el mensaje que cambia (p. ej. «Copiado»).
 */
const BrainMessageBubble = memo(function BrainMessageBubble({ message: m, index: i, copied, copyFailed, onCopy, onPanelAction }: {
    message: BrainMessage;
    index: number;
    copied: boolean;
    copyFailed: boolean;
    onCopy: (index: number, content: string) => Promise<void>;
    onPanelAction: (action: PanelActionId) => void;
}) {
    const t = useT();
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
                    ? 'bg-blue-600 text-white rounded-tr-none'
                    : 'bg-surface-2 text-slate-200 border border-gray-700/70 rounded-tl-none'
                    }`}>
                    {m.role === 'assistant' && m.library ? (
                        <BrainLibraryAnswer result={m.library} />
                    ) : m.role === 'assistant' && m.guide ? (
                        <BrainGuideAnswer result={m.guide} />
                    ) : m.role === 'assistant' ? (
                        <div className="prose prose-invert prose-sm max-w-none [&>h3]:text-indigo-400 [&>h3]:font-bold [&>h3]:mt-2 [&>h3]:mb-1 [&>ul]:list-disc [&>ul]:pl-4 [&>strong]:text-white">
                            <ReactMarkdown components={MARKDOWN_COMPONENTS}>
                                {m.content}
                            </ReactMarkdown>
                            <BrainExpertTeam experts={m.experts} timedOut={m.expertsTimedOut} summary={m.expertSummary} />
                            <BrainSources citations={m.citations} />
                        </div>
                    ) : (
                        m.content
                    )}
                    {m.role === 'assistant' && (
                        <BrainAnswerMeta message={m} onPanelAction={onPanelAction} />
                    )}
                    {m.role === 'assistant' && i > 0 && (
                        <button
                            type="button"
                            onClick={() => void onCopy(i, m.content)}
                            className="mt-2 block min-h-11 min-w-11 px-1 text-left text-xs text-indigo-300 hover:text-indigo-200"
                        >
                            {copied ? t('brain.panel.copied') : copyFailed ? <span role="alert">{t('brain.panel.copyFailed')}</span> : t('brain.panel.copy')}
                        </button>
                    )}
                </div>
            </div>
        </div>
    );
});
