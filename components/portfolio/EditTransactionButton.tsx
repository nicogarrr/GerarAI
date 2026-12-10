'use client';

import dynamic from 'next/dynamic';
import { useLazyDialog } from '@/hooks/useLazyDialog';
import { Button } from '@/components/ui/button';
import { Dialog, DialogTrigger } from '@/components/ui/dialog';
import { Pencil } from 'lucide-react';
import { useT } from '@/lib/i18n/client';
import type { PortfolioTransaction } from '@/lib/actions/portfolio.actions';

// El formulario de edición (buscador de ticker con autocompletado, selects,
// validación y la server action) solo hace falta al abrir el diálogo:
// importado estático viajaba en el bundle inicial de /portfolio una vez por
// fila de Movimientos. El gatillo queda eager con precarga del chunk en
// pointerdown/focus; el contenido llega al abrir (mismo patrón que
// AddTransactionButton).
const loadEditTransactionDialog = () => import('./EditTransactionDialog');
const EditTransactionDialog = dynamic(loadEditTransactionDialog, { loading: () => null });

type Props = {
    transaction: PortfolioTransaction;
    userId: string;
};

export default function EditTransactionButton({ transaction, userId }: Props) {
    const ti = useT();
    const { open, openedOnce, onOpenChange } = useLazyDialog();

    return (
        <Dialog open={open} onOpenChange={onOpenChange}>
            <DialogTrigger asChild>
                <Button
                    variant="ghost"
                    size="icon"
                    onPointerDown={() => void loadEditTransactionDialog()}
                    onFocus={() => void loadEditTransactionDialog()}
                    className="text-blue-400 hover:text-blue-300 hover:bg-blue-950/20"
                    // Botón solo-icono: sin nombre accesible el botón se
                    // anuncia como "botón" y no se sabe qué edita (WCAG 4.1.2).
                    aria-label={ti('portfolio.editTransaction.titleWithSymbol', { symbol: transaction.symbol })}
                >
                    <Pencil aria-hidden="true" className="h-4 w-4" />
                </Button>
            </DialogTrigger>
            {openedOnce && (
                <EditTransactionDialog
                    transaction={transaction}
                    userId={userId}
                    open={open}
                    onOpenChange={onOpenChange}
                />
            )}
        </Dialog>
    );
}
