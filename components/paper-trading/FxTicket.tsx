'use client';

import { useId, useRef, useState } from 'react';

import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { useLocale, useT, useFormat } from '@/lib/i18n/client';
import { paperTradingMessage, paperTradingReason } from '@/lib/paper-trading/messages-en';
import { useRouter } from 'next/navigation';
import type { Currency } from '@/lib/paper-trading/types';
import { clientOrderIdAfter, submitForConfirmation, type TicketConfirmation, parseEsNumber, type DemoStateView, type SubmitFx } from './submit';
import { invalidMessage, TicketFeedbackMessages, useExecutedAtLocal, type FieldInvalid, type TicketField } from './ticket-feedback';

function newClientOrderId(): string {
    return typeof crypto !== 'undefined' && 'randomUUID' in crypto
        ? crypto.randomUUID()
        : `fx-${Date.now()}-${Math.random().toString(36).slice(2)}`;
}

/**
 * Conversión EUR<->USD de la cuenta demo: operación manual simulada con el
 * tipo de cambio que introduce el usuario. No consulta ningún mercado.
 *
 * Guiado con datos REALES de la cuenta (prop `account`, del servidor): se
 * muestra el saldo disponible en la divisa ORIGEN antes de convertir, para
 * no descubrir el rechazo al enviar (misma guía que el ticket de órdenes).
 * Es información, no validación: el servidor decide. Sin `account` no se
 * muestra nada (nunca se inventa).
 */
export function FxTicket({ submitFx, onConfirmation, disabled, account = null }: { submitFx: SubmitFx; onConfirmation?: (state: TicketConfirmation) => void; disabled?: boolean; account?: DemoStateView | null }) {
    const ti = useT();
    const locale = useLocale();
    const f = useFormat();
    const uid = useId();
    const router = useRouter();
    const clientOrderId = useRef<string>(newClientOrderId());

    const [from, setFrom] = useState<Currency>('EUR');
    const [amount, setAmount] = useState('');
    const [rate, setRate] = useState('');
    const [executedAtLocal, setExecutedAtLocal] = useExecutedAtLocal();
    const [invalid, setInvalid] = useState<FieldInvalid>(null);
    // Feedback del envío (rechazo/fallo de la acción): persiste hasta el próximo envío.
    const [submitError, setSubmitError] = useState<string | null>(null);
    const [notice, setNotice] = useState<string | null>(null);
    const [duplicate, setDuplicate] = useState<string | null>(null);
    const [pending, setPending] = useState(false);

    const fieldKey = JSON.stringify([from, amount, rate, executedAtLocal]);
    const validationError = invalidMessage(invalid, fieldKey);
    // El campo con error se marca y se enlaza con el mensaje mientras el error siga vigente.
    const invalidField = validationError ? (invalid?.field ?? null) : null;
    const fieldA11y = (field: TicketField) => (invalidField === field
        ? { 'aria-invalid': true as const, 'aria-describedby': `${uid}-error` }
        : {});

    const to: Currency = from === 'EUR' ? 'USD' : 'EUR';
    // Saldo real en la divisa ORIGEN (prop account); null sin cuenta: no se muestra.
    const availableCash = account ? (from === 'EUR' ? account.cashEUR : account.cashUSD) : null;
    const numInputHint = ti('paperTrading.numInputHint');
    const parsedAmount = parseEsNumber(amount);
    const parsedRate = parseEsNumber(rate);
    const received =
        Number.isFinite(parsedAmount) && parsedAmount > 0 && Number.isFinite(parsedRate) && parsedRate > 0
            ? parsedAmount * parsedRate
            : null;

    async function onSubmit(event: React.FormEvent) {
        event.preventDefault();
        setNotice(null);
        setDuplicate(null);
        const fail = (message: string, field: TicketField) => {
            setInvalid({ key: fieldKey, message, field });
            document.getElementById(`${uid}-${field}`)?.focus();
        };
        if (!Number.isFinite(parsedAmount)) {
            fail(ti('paperTrading.fx.amountInvalid', { hint: numInputHint }), 'amount');
            return;
        }
        if (parsedAmount <= 0) {
            fail(ti('paperTrading.fx.amountPositive'), 'amount');
            return;
        }
        if (!Number.isFinite(parsedRate)) {
            fail(ti('paperTrading.fx.rateInvalid', { hint: numInputHint }), 'rate');
            return;
        }
        if (parsedRate <= 0) {
            fail(ti('paperTrading.fx.ratePositive'), 'rate');
            return;
        }
        const executedAt = new Date(executedAtLocal).getTime();
        if (!Number.isFinite(executedAt)) {
            fail(ti('paperTrading.fx.dateRequired'), 'executed');
            return;
        }
        if (executedAt > Date.now()) {
            fail(ti('paperTrading.fx.dateFuture'), 'executed');
            return;
        }
        setInvalid(null);
        setSubmitError(null);
        setPending(true);
        try {
            const result = await submitForConfirmation(submitFx, {
                from,
                to,
                amount: parsedAmount,
                rate: parsedRate,
                executedAt,
                clientOrderId: clientOrderId.current,
            }, onConfirmation);
            if (!result) {
                setSubmitError(ti('paperTrading.panel.submitUnconfirmed'));
                return;
            }
            if (result.ok) {
                if (result.outcome === 'filled') {
                    setNotice(ti('paperTrading.fx.filled'));
                    setAmount('');
                    setRate('');
                    router.refresh();
                } else if (result.outcome === 'duplicate') {
                    setDuplicate(
                        result.reason
                            ? ti('paperTrading.fx.duplicateRejected', { reason: paperTradingReason(result.reason, locale) })
                            : ti('paperTrading.fx.duplicateFill'),
                    );
                } else {
                    setSubmitError(ti('paperTrading.fx.rejected', { reason: result.reason ? paperTradingReason(result.reason, locale) : ti('paperTrading.ticket.reasonMissing') }));
                }
                clientOrderId.current = clientOrderIdAfter(result, clientOrderId.current, newClientOrderId);
            } else {
                // Fallo desconocido (red/servidor): id CONSERVADO, reintento idempotente.
                setSubmitError(paperTradingMessage(result.error, locale));
            }
        } finally {
            setPending(false);
        }
    }

    return (
        <form onSubmit={onSubmit} aria-label={ti('paperTrading.fx.ariaLabel')} className="space-y-4">
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-4">
                <div className="space-y-1.5">
                    <Label htmlFor={`${uid}-from`}>{ti('paperTrading.fx.fromLabel')}</Label>
                    <div className="flex gap-2" role="group" aria-label={ti('paperTrading.fx.fromGroup')}>
                        {(['EUR', 'USD'] as const).map((value) => (
                            <Button
                                key={value}
                                type="button"
                                size="sm"
                                variant={from === value ? 'default' : 'outline'}
                                onClick={() => setFrom(value)}
                                aria-pressed={from === value}
                            >
                                {value}
                            </Button>
                        ))}
                    </div>
                </div>
                <div className="space-y-1.5">
                    <Label htmlFor={`${uid}-amount`}>{ti('paperTrading.fx.amountLabel', { from })}</Label>
                    <Input
                        style={{ minHeight: 44 }}
                        className="placeholder:text-gray-500"
                        {...fieldA11y('amount')}
                        id={`${uid}-amount`}
                        value={amount}
                        onChange={(event) => setAmount(event.target.value)}
                        inputMode="decimal"
                        placeholder={ti('paperTrading.fx.amountPh')}
                        required
                    />
                </div>
                <div className="space-y-1.5">
                    <Label htmlFor={`${uid}-rate`}>
                        {ti('paperTrading.fx.rateLabel', { from, to })}
                    </Label>
                    <Input
                        style={{ minHeight: 44 }}
                        className="placeholder:text-gray-500"
                        {...fieldA11y('rate')}
                        id={`${uid}-rate`}
                        value={rate}
                        onChange={(event) => setRate(event.target.value)}
                        inputMode="decimal"
                        placeholder={from === 'EUR' ? ti('paperTrading.fx.ratePhEur') : ti('paperTrading.fx.ratePhUsd')}
                        required
                    />
                </div>
                <div className="space-y-1.5">
                    <Label htmlFor={`${uid}-executed`}>{ti('paperTrading.fx.dateLabel')}</Label>
                    <Input
                        style={{ minHeight: 44 }}
                        {...fieldA11y('executed')}
                        id={`${uid}-executed`}
                        type="datetime-local"
                        value={executedAtLocal}
                        onChange={(event) => setExecutedAtLocal(event.target.value)}
                        required
                    />
                </div>
            </div>

            <p className="text-xs text-gray-500">
                {ti('paperTrading.fx.formatHint')} {ti('paperTrading.fx.note')}
                {received !== null ? (
                    <>
                        {' '}
                        {ti('paperTrading.fx.receivePart', { amount: f.formatMoney(received, to) })}
                    </>
                ) : null}
                {availableCash !== null ? (
                    <>
                        {' '}
                        {ti('paperTrading.fx.guidanceCash', { cash: f.formatMoney(availableCash, from) })}
                    </>
                ) : null}
            </p>

            <TicketFeedbackMessages
                errorId={`${uid}-error`}
                validationError={validationError}
                submitError={submitError}
                notice={notice}
                duplicate={duplicate}
            />

            <Button type="submit" variant="outline" disabled={disabled || pending}>
                {pending ? ti('paperTrading.fx.submitPending') : ti('paperTrading.fx.submit')}
            </Button>
        </form>
    );
}
