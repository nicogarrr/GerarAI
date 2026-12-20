'use client';

import { useCallback, useId, useLayoutEffect, useRef, useState } from 'react';
import { useRouter } from 'next/navigation';
import { CheckCheck, XCircle } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { approveThesis } from '@/lib/actions/thesis-jobs.actions';
import { showErrorToast } from '@/lib/toast';
import { preserveScrollPosition } from '@/lib/utils/scroll-anchor';
import { isNextRedirectError } from '@/lib/types/errors';
import { lazyToast as toast } from '@/lib/lazy-toast';
import { useT } from '@/lib/i18n/client';
import {
    thesisApproveBlockReason,
    type ThesisApproveBlockReason,
    type ThesisContentState,
} from '@/lib/research/thesis-publication';

/** Estados desde los que el backend rechaza publicar (409): no hay nada
 *  aprobable. Mismo criterio que NON_APPROVABLE_STATUSES del backend. */
type Decision = 'approved' | 'rejected';
type Confirmation = { decision: Decision; ticker: string; versionId: number };

const BLOCK_REASON_KEYS = {
    insufficient_data: 'research.thesisApprove.reason.insufficientData',
    draft_failed_audit: 'research.thesisApprove.reason.failedAudit',
    not_approvable_status: 'research.thesisApprove.reason.notPublishable',
    empty_content: 'research.thesisApprove.reason.emptyContent',
    withheld: 'research.thesisApprove.reason.withheld',
    inferred_inputs: 'research.thesisApprove.reason.inferredInputs',
    valuation_not_publishable: 'research.thesisApprove.reason.valuationNotPublishable',
    missing_inputs: 'research.thesisApprove.reason.missingInputs',
    evidence_degraded: 'research.thesisApprove.reason.evidenceDegraded',
} as const satisfies Record<Exclude<ThesisApproveBlockReason, 'already_published'>, string>;

/**
 * Aprobacion manual de la ultima tesis (POST /thesis/{ticker}/approve).
 * La aprobacion automatica por Telegram queda documentada como futura:
 * este boton es hoy la unica via que cambia el estado.
 *
 * Flujo honesto: publicar una version ya publicada o no aprobable solo
 * producia un 409; el boton ahora lo impide y lo explica. Tras publicar,
 * el boton cambia de estado visual: deshabilitado y «Publicada vX», para
 * que la vista no siga ofreciendo una accion que ya no existe. El aviso
 * confirma tambien el indexado en la Biblioteca tal como lo devuelve el
 * backend (knowledge_sync), sin suponerlo.
 */
export default function ThesisApproveButton({
    ticker,
    thesisVersionId = null,
    disabled = false,
    latestStatus = null,
    latestVersion = null,
    riskNotes = [],
    olderPublishedVersion = null,
    contentState = 'unknown',
    withheld = false,
    inferredInputs = false,
    valuationPublishable = null,
    missingInputs = 0,
    evidenceDegraded = false,
    rating = null,
}: {
    ticker: string;
    /** Id de la version mostrada: la decision recae sobre ella, no sobre «la ultima». */
    thesisVersionId?: number | null;
    /** Sin versiones de tesis no hay nada que aprobar/rechazar (B17). */
    disabled?: boolean;
    /** Estado de la ultima version; gobierna si "Aprobar" tiene sentido. */
    latestStatus?: string | null;
    /** Numero de la ultima version, para nombrarla en la explicacion. */
    latestVersion?: number | null;
    /** Motivos por los que publicar esta versión merece una confirmación explícita. */
    riskNotes?: string[];
    /** Versión publicada anterior (si existe): rechazar la última no la retira. */
    olderPublishedVersion?: number | null;
    /** Contenido real de la versión mostrada; sin 'present' no hay decisión. */
    contentState?: ThesisContentState;
    /** Valoración retenida/no publicable (puerta de publicación backend). */
    withheld?: boolean;
    /** Inputs inferidos que retienen la valoración (puerta backend). */
    inferredInputs?: boolean;
    /** Valoración publicable; `false` bloquea, `null` = sin señal. */
    valuationPublishable?: boolean | null;
    /** Inputs del modelo pendientes; >0 bloquea. */
    missingInputs?: number;
    /** Evidencia documental incompleta/sin verificar. */
    evidenceDegraded?: boolean;
    /** Rating del motor (`blocked`/`insufficient_data` no publicable). */
    rating?: string | null;
}) {
    const router = useRouter();
    const t = useT();
    const [pending, setPending] = useState<Decision | null>(null);
    const [confirmation, setConfirmation] = useState<Confirmation | null>(null);
    const actionContext = useRef<symbol | null>(null);
    const actionInFlight = useRef(false);
    const groupRef = useRef<HTMLDivElement>(null);
    const approveRef = useRef<HTMLButtonElement>(null);
    const rejectRef = useRef<HTMLButtonElement>(null);

    const alreadyPublished = latestStatus === 'published';
    const blockReason = thesisApproveBlockReason({ status: latestStatus, contentState, withheld, inferredInputs, valuationPublishable, missingInputs, evidenceDegraded, rating });
    const notApprovableReason = blockReason && blockReason !== 'already_published'
        ? t(BLOCK_REASON_KEYS[blockReason])
        : undefined;
    const approveBlocked = disabled || thesisVersionId === null || alreadyPublished || notApprovableReason !== undefined;
    const blockNoteId = useId();
    // En todo estado bloqueado/no publicable (sin datos, auditoría fallida,
    // estado no aprobable, valoración retenida/no publicable, inputs inferidos
    // o pendientes, evidencia degradada o contenido vacío/placeholder/
    // sin verificar) tampoco se rechaza: no hay una tesis decidible y el
    // backend responde 409 a ambas decisiones. La única excepción es la ya
    // publicada, que sí se puede retirar rechazándola.
    const canReject = !disabled && thesisVersionId !== null &&
        (alreadyPublished || notApprovableReason === undefined);
    const confirmationStillApplies = confirmation !== null && confirmation.ticker === ticker &&
        confirmation.versionId === thesisVersionId && (confirmation.decision === 'approved' ? !approveBlocked : canReject);
    const confirming = confirmationStillApplies ? confirmation.decision : null;
    const decisionContextKey = JSON.stringify([
        ticker, thesisVersionId, latestVersion, latestStatus, olderPublishedVersion, approveBlocked, canReject, riskNotes, contentState, withheld, inferredInputs, valuationPublishable, missingInputs, evidenceDegraded, rating,
    ]);
    useLayoutEffect(() => {
        actionContext.current = Symbol('thesis decision context');
        return () => { actionContext.current = null; };
    }, [decisionContextKey]);

    const confirmationRef = useCallback((row: HTMLDivElement | null) => {
        if (!row) return;
        return () => {
            const doc = row.ownerDocument;
            if (!row.contains(doc.activeElement)) return;
            // The ref detaches before this row is removed. Keep unrelated focus
            // where it is and do not move focus if the entire panel unmounted.
            queueMicrotask(() => {
                const group = groupRef.current;
                if (!group || row.isConnected || doc.activeElement !== doc.body) return;
                const trigger = row.dataset.confirmation === 'approved' ? approveRef.current : rejectRef.current;
                (trigger && !trigger.disabled ? trigger : group).focus({ preventScroll: true });
            });
        };
    }, []);
    // Discard a stale confirmation during render, so it cannot reappear even
    // if the old version comes back via navigation or a later refresh.
    if (confirmation && !confirmationStillApplies) setConfirmation(null);
    // Con la version ya publicada el estado lo dice el propio boton
    // («Publicada vX»): una leyenda al lado repetiria lo mismo.
    const blockNote = disabled
        ? t('research.thesisApprove.noVersions')
        : alreadyPublished
          ? null
          : notApprovableReason !== undefined
            ? t('research.thesisApprove.cannotPublish', { version: latestVersion ?? '?', reason: notApprovableReason })
            : null;
    // Estado unico y coherente junto a la decision: la ultima version sin
    // publicar y la publicada vigente son dos versiones distintas y se
    // nombran las dos (antes «borrador v78 no publicable» convivia con un
    // «tesis publicada» de otra version sin decir cual era cual).
    const stateNote = !disabled && !alreadyPublished && latestVersion !== null
        ? olderPublishedVersion !== null
            ? t('research.thesisApprove.stateUnpublishedOlder', { version: latestVersion, published: olderPublishedVersion })
            : t('research.thesisApprove.stateUnpublishedNone', { version: latestVersion })
        : null;

    const decide = async (decision: Decision, confirmed = false) => {
        if (thesisVersionId === null || actionInFlight.current || (decision === 'approved' ? approveBlocked : !canReject)) return;
        // Only the initial click can open confirmation, for this exact target.
        if (!confirmed && (decision === 'rejected' || riskNotes.length > 0)) {
            setConfirmation({ decision, ticker, versionId: thesisVersionId });
            return;
        }
        const contextAtSend = actionContext.current;
        if (contextAtSend === null) return;
        const stillCurrent = () => actionContext.current === contextAtSend;
        actionInFlight.current = true;
        setConfirmation(null);
        setPending(decision);
        try {
            const result = await approveThesis(ticker, decision, thesisVersionId);
            // These notices name only the version, so never show them in another view.
            if (!stillCurrent()) return;
            if (result.decision === 'approved') {
                const sync = result.knowledge_sync?.status;
                if (sync === 'indexed') {
                    toast.success(t('research.thesisApprove.approvedIndexed', { version: result.version }));
                } else if (sync === 'unchanged') {
                    toast.success(t('research.thesisApprove.approvedUnchanged', { version: result.version }));
                } else if (sync === 'failed') {
                    toast.warning(t('research.thesisApprove.approvedIndexFailed', { version: result.version }));
                } else {
                    toast.success(t('research.thesisApprove.approved', { version: result.version }));
                }
            } else {
                toast.success(
                    result.knowledge_sync?.status === 'removed'
                        ? t('research.thesisApprove.rejectedRemoved', { version: result.version })
                        : t('research.thesisApprove.rejected', { version: result.version }),
                );
                if (olderPublishedVersion !== null) {
                    toast.info(t('research.thesisApprove.olderStillPublished', { version: olderPublishedVersion }));
                }
            }
            // F391: sin refresh el memo y el historial siguen mostrando el estado anterior.
            // El ancla de scroll se conserva: el lector no pierde su sitio.
            preserveScrollPosition(() => router.refresh());
        } catch (exc) {
            if (isNextRedirectError(exc)) throw exc;
            // 409 de version superada: entro una version nueva tras abrir
            // esta. No se publico nada; se avisa y se refresca para revisar
            // la actual antes de decidir.
            if (exc instanceof Error && exc.message.includes('is stale')) {
                toast.warning(t('research.thesisApprove.staleVersion'));
                if (stillCurrent()) preserveScrollPosition(() => router.refresh());
            } else if (stillCurrent()) {
                showErrorToast(exc, { onRetry: () => {
                    if (stillCurrent()) void decide(decision);
                } });
            } else {
                showErrorToast(exc);
            }
        } finally {
            actionInFlight.current = false;
            setPending(null);
        }
    };

    return (
        <div
            ref={groupRef}
            tabIndex={-1}
            className="flex flex-wrap items-center gap-2 focus-visible:outline focus-visible:outline-teal-300"
            title={t('research.thesisApprove.manualTitle')}
        >
            <Button
                ref={approveRef}
                type="button"
                size="sm"
                // F288: sin versiones (disabled) el primario casi blanco al 50%
                // de opacidad seguia siendo lo mas luminoso de la vista y se
                // leia como accion principal activa. Deshabilitado se rinde
                // como outline (claramente secundario) + leyenda visible.
                variant={approveBlocked ? 'outline' : 'default'}
                onClick={() => decide('approved')}
                disabled={approveBlocked || pending !== null}
                aria-busy={pending !== null}
                aria-describedby={blockNote ? blockNoteId : undefined}
            >
                <CheckCheck aria-hidden="true" className="mr-2 h-4 w-4" />
                {pending === 'approved'
                    ? t('research.thesisApprove.approving')
                    : alreadyPublished
                      ? t('research.thesisApprove.published', { version: latestVersion ?? '?' })
                      : t('research.thesisApprove.approve')}
            </Button>
            <Button
                ref={rejectRef}
                type="button"
                size="sm"
                variant="outline"
                onClick={() => decide('rejected')}
                disabled={!canReject || pending !== null}
                aria-busy={pending !== null}
                aria-describedby={blockNote ? blockNoteId : undefined}
            >
                <XCircle aria-hidden="true" className="mr-2 h-4 w-4" />
                {pending === 'rejected' ? t('research.thesisApprove.rejecting') : t('research.thesisApprove.reject')}
            </Button>
            {blockNote ? (
                <span id={blockNoteId} className="text-xs text-gray-500">{blockNote}</span>
            ) : null}
            {stateNote ? (
                <span className="text-xs text-gray-400">{stateNote}</span>
            ) : null}
            {confirming === 'approved' ? (
                <div ref={confirmationRef} data-confirmation="approved" role="alert" className="w-full rounded-lg border border-gray-700/70 bg-gray-800/20 p-3 text-sm text-gray-300">
                    <p className="font-medium">{t('research.thesisApprove.notFinal')}</p>
                    <ul className="mt-1 list-disc pl-5">
                        {riskNotes.map((note) => (
                            <li key={note}>{note}</li>
                        ))}
                    </ul>
                    <p className="mt-2 text-xs text-gray-400/80">
                        {t('research.thesisApprove.publishEffect')}
                    </p>
                    <div className="mt-2 flex flex-wrap gap-2">
                        <Button type="button" size="sm" className="h-auto min-h-11 max-w-full whitespace-normal text-center" onClick={() => confirming === 'approved' && decide('approved', true)} disabled={pending !== null}>
                            {t('research.thesisApprove.publishAnyway')}
                        </Button>
                        <Button type="button" size="sm" variant="outline" className="h-auto min-h-11 max-w-full whitespace-normal text-center" onClick={() => setConfirmation(null)}>
                            {t('research.thesisApprove.cancel')}
                        </Button>
                    </div>
                </div>
            ) : null}
            {confirming === 'rejected' ? (
                <div ref={confirmationRef} data-confirmation="rejected" role="alert" className="w-full rounded-lg border border-gray-700/70 bg-gray-800/20 p-3 text-sm text-gray-300">
                    <p className="font-medium">{t('research.thesisApprove.rejectEffect', { version: latestVersion ?? '?' })}</p>
                    {olderPublishedVersion !== null ? (
                        <p className="mt-1 text-xs text-gray-400/80">
                            {t('research.thesisApprove.olderStillPublished', { version: olderPublishedVersion })}
                        </p>
                    ) : null}
                    <div className="mt-2 flex flex-wrap gap-2">
                        <Button type="button" size="sm" className="h-auto min-h-11 max-w-full whitespace-normal text-center" onClick={() => confirming === 'rejected' && decide('rejected', true)} disabled={pending !== null}>
                            {t('research.thesisApprove.rejectAnyway')}
                        </Button>
                        <Button type="button" size="sm" variant="outline" className="h-auto min-h-11 max-w-full whitespace-normal text-center" onClick={() => setConfirmation(null)}>
                            {t('research.thesisApprove.cancel')}
                        </Button>
                    </div>
                </div>
            ) : null}
        </div>
    );
}
