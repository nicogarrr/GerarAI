'use client';

import { useId, useRef, useState } from 'react';
import { useRouter } from 'next/navigation';

import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { useLocale, useT } from '@/lib/i18n/client';
import { paperTradingMessage, paperTradingReason } from '@/lib/paper-trading/messages-en';
import { clientOrderIdAfter, submitForConfirmation, type TicketConfirmation, type DemoStateView, type SubmitSplit } from './submit';
import { invalidMessage, TicketFeedbackMessages, useExecutedAtLocal, type FieldInvalid, type TicketField } from './ticket-feedback';

function newClientOrderId(): string {
    return typeof crypto !== 'undefined' && 'randomUUID' in crypto
        ? crypto.randomUUID()
        : `split-${Date.now()}-${Math.random().toString(36).slice(2)}`;
}

/**
 * Registro manual de un split de acciones: el usuario indica símbolo y razón
 * (nuevas por antiguas) y fecha. No mueve efectivo; el servidor decide y
 * rechaza si no hay posición o si quedarían acciones fraccionarias.
 */
export function SplitTicket({ submitSplit, onConfirmation, disabled, account = null }: { submitSplit: SubmitSplit; onConfirmation?: (state: TicketConfirmation) => void; disabled?: boolean; account?: DemoStateView | null }) {
    const ti = useT();
    const locale = useLocale();
    const uid = useId();
    const router = useRouter();
    const clientOrderId = useRef<string>(newClientOrderId());
    const [symbol, setSymbol] = useState('');
    const [ratioNew, setRatioNew] = useState('2');
    const [ratioOld, setRatioOld] = useState('1');
    const [executedAtLocal, setExecutedAtLocal] = useExecutedAtLocal();
    const [invalid, setInvalid] = useState<FieldInvalid>(null);
    const [submitError, setSubmitError] = useState<string | null>(null);
    const [notice, setNotice] = useState<string | null>(null);
    const [duplicate, setDuplicate] = useState<string | null>(null);
    const [pending, setPending] = useState(false);

    const fieldKey = JSON.stringify([symbol, ratioNew, ratioOld, executedAtLocal]);
    const validationError = invalidMessage(invalid, fieldKey);
    // El campo con error se marca y se enlaza con el mensaje mientras el error siga vigente.
    const invalidField = validationError ? (invalid?.field ?? null) : null;
    const fieldA11y = (field: TicketField) => (invalidField === field
        ? { 'aria-invalid': true as const, 'aria-describedby': `${uid}-error` }
        : {});
    const held = account ? account.positions.filter((p) => p.kind === 'accion').map((p) => p.instrumentKey.replace(/^A:/, '')) : [];

    async function onSubmit(event: React.FormEvent) {
        event.preventDefault();
        setNotice(null);
        setDuplicate(null);
        const sym = symbol.trim().toUpperCase();
        const n = Number(ratioNew);
        const o = Number(ratioOld);
        const executedAt = new Date(executedAtLocal).getTime();
        const fail = (message: string, field: TicketField) => {
            setInvalid({ key: fieldKey, message, field });
            document.getElementById(`${uid}-${field}`)?.focus();
        };
        if (!sym) return fail(ti('paperTrading.split.symbolRequired'), 'symbol');
        if (!Number.isInteger(n) || !Number.isInteger(o) || n < 1 || o < 1 || n > 1000 || o > 1000) return fail(ti('paperTrading.split.ratioInvalid'), !Number.isInteger(n) || n < 1 || n > 1000 ? 'new' : 'old');
        if (n === o) return fail(ti('paperTrading.split.ratioSame'), 'new');
        if (!Number.isFinite(executedAt)) return fail(ti('paperTrading.split.dateRequired'), 'executed');
        if (executedAt > Date.now()) return fail(ti('paperTrading.split.dateFuture'), 'executed');
        setInvalid(null);
        setSubmitError(null);
        setPending(true);
        try {
            const result = await submitForConfirmation(submitSplit, { symbol: sym, ratioNew: n, ratioOld: o, executedAt, clientOrderId: clientOrderId.current }, onConfirmation);
            if (!result) {
                setSubmitError(ti('paperTrading.panel.submitUnconfirmed'));
                return;
            }
            if (result.ok) {
                if (result.outcome === 'filled') {
                    setNotice(ti('paperTrading.split.filled'));
                    router.refresh();
                } else if (result.outcome === 'duplicate') {
                    setDuplicate(result.reason ? ti('paperTrading.split.duplicateRejected', { reason: paperTradingReason(result.reason, locale) }) : ti('paperTrading.split.duplicateFill'));
                } else {
                    setSubmitError(ti('paperTrading.split.rejected', { reason: result.reason ? paperTradingReason(result.reason, locale) : ti('paperTrading.ticket.reasonMissing') }));
                }
                clientOrderId.current = clientOrderIdAfter(result, clientOrderId.current, newClientOrderId);
            } else {
                setSubmitError(paperTradingMessage(result.error, locale));
            }
        } finally {
            setPending(false);
        }
    }

    return (
        <form onSubmit={onSubmit} aria-label={ti('paperTrading.split.ariaLabel')} className="space-y-4">
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-4">
                <div className="space-y-1.5">
                    <Label htmlFor={`${uid}-symbol`}>{ti('paperTrading.split.symbolLabel')}</Label>
                    <Input style={{ minHeight: 44 }} {...fieldA11y('symbol')} id={`${uid}-symbol`} value={symbol} onChange={(e) => setSymbol(e.target.value)} list={`${uid}-held`} autoCapitalize="characters" required />
                    <datalist id={`${uid}-held`}>{held.map((h) => <option key={h} value={h} />)}</datalist>
                </div>
                <div className="space-y-1.5">
                    <Label htmlFor={`${uid}-new`}>{ti('paperTrading.split.newLabel')}</Label>
                    <Input style={{ minHeight: 44 }} {...fieldA11y('new')} id={`${uid}-new`} value={ratioNew} onChange={(e) => setRatioNew(e.target.value)} inputMode="numeric" required />
                </div>
                <div className="space-y-1.5">
                    <Label htmlFor={`${uid}-old`}>{ti('paperTrading.split.oldLabel')}</Label>
                    <Input style={{ minHeight: 44 }} {...fieldA11y('old')} id={`${uid}-old`} value={ratioOld} onChange={(e) => setRatioOld(e.target.value)} inputMode="numeric" required />
                </div>
                <div className="space-y-1.5">
                    <Label htmlFor={`${uid}-executed`}>{ti('paperTrading.split.dateLabel')}</Label>
                    <Input style={{ minHeight: 44 }} {...fieldA11y('executed')} id={`${uid}-executed`} type="datetime-local" value={executedAtLocal} onChange={(e) => setExecutedAtLocal(e.target.value)} required />
                </div>
            </div>
            <p className="text-xs text-gray-500">{ti('paperTrading.split.note')}</p>
            <TicketFeedbackMessages errorId={`${uid}-error`} validationError={validationError} submitError={submitError} notice={notice} duplicate={duplicate} />
            <Button type="submit" variant="outline" disabled={disabled || pending}>
                {pending ? ti('paperTrading.split.submitPending') : ti('paperTrading.split.submit')}
            </Button>
        </form>
    );
}
