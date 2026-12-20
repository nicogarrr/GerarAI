'use client';

import dynamic from 'next/dynamic';
import { Wallet } from 'lucide-react';
import { useLazyDialog } from '@/hooks/useLazyDialog';
import { Button } from '@/components/ui/button';
import { Dialog, DialogTrigger } from '@/components/ui/dialog';
import { useT } from '@/lib/i18n/client';

const loadCashBalanceDialog = () => import('./CashBalanceDialogContent');
const CashBalanceDialogContent = dynamic(loadCashBalanceDialog, { loading: () => null });

/**
 * Foto manual del efectivo disponible por divisa. Gatillo eager con precarga
 * del diálogo en pointerdown/focus (mismo patrón que AddTransactionButton).
 */
export default function CashBalanceDialog({ baseCurrency }: { baseCurrency: string }) {
    const t = useT();
    const { open, openedOnce, onOpenChange, setOpen } = useLazyDialog();

    return (
        <Dialog open={open} onOpenChange={onOpenChange}>
            <DialogTrigger asChild>
                <Button
                    type="button"
                    variant="outline"
                    className="gap-2"
                    onPointerDown={() => void loadCashBalanceDialog()}
                    onFocus={() => void loadCashBalanceDialog()}
                >
                    <Wallet aria-hidden="true" className="h-4 w-4" />
                    {t('portfolio.cashBalance.trigger')}
                </Button>
            </DialogTrigger>
            {openedOnce ? (
                <CashBalanceDialogContent
                    baseCurrency={baseCurrency}
                    open={open}
                    onClose={() => setOpen(false)}
                />
            ) : null}
        </Dialog>
    );
}
