'use client';

import { useEffect, useRef, useState } from 'react';
import { Label } from '@/components/ui/label';
import {
    DialogContent,
    DialogDescription,
    DialogHeader,
    DialogTitle,
} from '@/components/ui/dialog';
import { TickerSearchInput } from '@/components/search/TickerSearchInput';
import { updateTransaction, type PortfolioTransaction } from '@/lib/actions/portfolio.actions';
import { useRouter } from 'next/navigation';
import { lazyToast as toast } from '@/lib/lazy-toast';
import { showErrorToast } from '@/lib/toast';
import { isNextRedirectError } from '@/lib/types/errors';
import { hasTransactionErrors, validateTransactionForm, type TransactionFormErrors } from './transactionValidation';
import { TransactionFormFields } from './TransactionFormFields';
import { parseLocalizedNumber } from '@/lib/i18n/parse-number';
import { useFormat, useLocale, useT } from '@/lib/i18n/client';
import type { Formatters } from '@/lib/format';


type Props = {
    transaction: PortfolioTransaction;
    userId: string;
    // El estado open vive en el gatillo (EditTransactionButton, eager); este
    // componente es solo el contenido y llega por chunk diferido al abrir.
    open: boolean;
    onOpenChange: (next: boolean) => void;
};

function initialForm(transaction: PortfolioTransaction, f: Formatters) {
    return {
        symbol: transaction.symbol,
        type: transaction.type,
        quantity: f.formatNumberForInput(transaction.quantity),
        price: f.formatNumberForInput(transaction.price),
        // Sin dato de comisión en la fila el campo queda vacío: guardar sin tocarlo OMITE fees y el backend conserva la registrada (nunca se resetea a 0).
        fees: transaction.fees === undefined ? '' : f.formatNumberForInput(transaction.fees),
        date: transaction.date.slice(0, 10),
        notes: transaction.notes || '',
        // La divisa guardada se conserva aunque no esté en la lista corta
        // (SEK, DKK, NOK… de IBKR): antes el selector salía en blanco.
        currency: transaction.currency || 'USD',
    };
}

export default function EditTransactionDialog({ transaction, userId, open, onOpenChange }: Props) {
    const ti = useT();
    const locale = useLocale();
    const f = useFormat();
    const router = useRouter();
    const [loading, setLoading] = useState(false);
    const [fieldErrors, setFieldErrors] = useState<TransactionFormErrors>({});
    // Rechazo del ledger: se queda a la vista, un toast desaparece antes de poder corregir.
    const [submitError, setSubmitError] = useState<string | null>(null);
    const submitErrorRef = useRef<HTMLParagraphElement>(null);
    // El botón Guardar queda con el foco: lleva el foco al motivo del rechazo para que no pase desapercibido.
    useEffect(() => { if (submitError) submitErrorRef.current?.focus(); }, [submitError]);
    const formRef = useRef<HTMLFormElement>(null);
    // Un símbolo inválido deja el foco en el botón: llévalo al buscador (dentro de este formulario).
    useEffect(() => {
      if (fieldErrors.symbol) formRef.current?.querySelector<HTMLElement>('#symbol')?.focus();
    }, [fieldErrors]);

    const [formData, setFormData] = useState(() => initialForm(transaction, f));
    // Cada apertura parte de lo guardado: antes, cancelar tras tocar campos
    // dejaba esos cambios sin guardar en el formulario y al reabrirlo parecían
    // los datos reales del movimiento. El componente queda montado tras la
    // primera apertura, así que el reseteo va por transición cerrado->abierto
    // (el ref evita resets espurios si cambian otras dependencias).
    const wasOpenRef = useRef(false);
    useEffect(() => {
        if (open && !wasOpenRef.current) {
            setFormData(initialForm(transaction, f));
            setFieldErrors({});
            setSubmitError(null);
        }
        wasOpenRef.current = open;
    }, [open, transaction, f]);

    const handleSubmit = async (e: React.FormEvent) => {
        e.preventDefault();
        const errors = validateTransactionForm(formData, new Date(), { ti, locale });
        setFieldErrors(errors);
        if (hasTransactionErrors(errors)) return;
        setSubmitError(null);
        setLoading(true);

        try {
            const result = await updateTransaction(
                userId,
                transaction._id,
                formData.symbol,
                formData.type,
                parseLocalizedNumber(formData.quantity, locale) ?? 0,
                parseLocalizedNumber(formData.price, locale) ?? 0,
                new Date(formData.date),
                formData.notes || undefined,
                formData.currency,
                // Sin dato de comisión en la fila no se envía (el backend conserva la registrada).
                transaction.fees === undefined && formData.fees.trim() === ''
                    ? undefined
                    : (parseLocalizedNumber(formData.fees, locale) ?? 0),
            );
            // Rechazo conocido del ledger: el diálogo sigue abierto con el motivo en español.
            if (result?.success === false) {
                setSubmitError(result.error ?? ti('portfolio.editTransaction.toastError'));
                return;
            }
            onOpenChange(false);
            toast.success(ti('portfolio.editTransaction.toastSuccess'));
            router.refresh();
        } catch (error) {
            // Nunca tragar un redirect de Next (p. ej. sesión caducada): debe navegar.
            if (isNextRedirectError(error)) throw error;
            showErrorToast(error);
        } finally {
            setLoading(false);
        }
    };

    return (
        // Sin autofoco al abrir: Radix enfoca el primer campo (Símbolo) y
        // TickerSearchInput lanza una búsqueda con el ticker precargado,
        // abriendo el desplegable encima de Moneda/Tipo/Cantidad/Precio,
        // que son los campos que sí se editan. El foco queda en el diálogo
        // y el primer Tab entra al formulario.
        <DialogContent
            className="bg-gray-900 border-gray-700 max-w-md max-h-[90dvh] overflow-y-auto"
            onOpenAutoFocus={(event) => event.preventDefault()}
        >
                <DialogHeader>
                    <DialogTitle className="text-gray-100">{ti('portfolio.editTransaction.title')}</DialogTitle>
                    <DialogDescription className="text-gray-400">
                        {ti('portfolio.editTransaction.description')}
                    </DialogDescription>
                </DialogHeader>
                <form ref={formRef} onSubmit={handleSubmit} noValidate className="space-y-4">
                    <div className="space-y-2">
                        <Label htmlFor="symbol" className="text-gray-300">{ti('portfolio.editTransaction.symbolLabel')}</Label>
                        <TickerSearchInput
                            id="symbol"
                            invalid={!!fieldErrors.symbol}
                            describedBy="symbol-error"
                            value={formData.symbol}
                            onValueChange={(value) => setFormData({ ...formData, symbol: value.toUpperCase() })}
                            onSelect={(stock) => setFormData({ ...formData, symbol: stock.symbol })}
                            required
                            className="bg-gray-800 border-gray-700 text-gray-100"
                        />
                        {fieldErrors.symbol && (
                            <p id="symbol-error" role="alert" className="text-sm text-red-400">{fieldErrors.symbol}</p>
                        )}
                    </div>

                    <TransactionFormFields
                        formData={formData}
                        onPatch={(patch) => setFormData({ ...formData, ...patch })}
                        fieldErrors={fieldErrors}
                        currencyId="edit-currency"
                        feesId="edit-fees"
                        onCancel={() => onOpenChange(false)}
                        saveLabel={ti('portfolio.editTransaction.save')}
                        loading={loading}
                        busy
                    />
                    {submitError ? <p ref={submitErrorRef} tabIndex={-1} role="alert" className="text-sm text-red-400 outline-none">{submitError}</p> : null}
                </form>
        </DialogContent>
    );
}
