'use client';

import { useState } from 'react';
import { useRouter } from 'next/navigation';
import { Button } from '@/components/ui/button';
import { RefreshCw } from 'lucide-react';
import { refreshPortfolioQuotes, updateAllPortfolioPrices } from '@/lib/actions/portfolio.actions';
import { lazyToast as toast } from '@/lib/lazy-toast';
import { showErrorToast } from '@/lib/toast';
import { useT } from '@/lib/i18n/client';

interface RefreshPortfolioButtonProps {
    userId: string;
}

export default function RefreshPortfolioButton({ userId }: RefreshPortfolioButtonProps) {
    const ti = useT();
    const [isRefreshing, setIsRefreshing] = useState(false);
    const router = useRouter();

    async function handleRefresh() {
        setIsRefreshing(true);
        try {
            try {
                // Solo las empresas con posiciones: el barrido del universo
                // completo (/refresh-market) tarda minutos y no cabe en un
                // botón. Si el proveedor falla, conservamos las últimas
                // lecturas guardadas y lo decimos, nunca inventamos precios.
                await refreshPortfolioQuotes(userId);
                toast.success(ti('portfolio.refresh.toast'));
            } catch {
                await updateAllPortfolioPrices(userId);
                toast.warning(ti('portfolio.refresh.toastFallback'));
            }
            router.refresh();
        } catch (error) {
            showErrorToast(error, { onRetry: handleRefresh });
        } finally {
            setTimeout(() => setIsRefreshing(false), 1000);
        }
    }

    return (
        <Button
            variant="outline"
            size="icon"
            onClick={handleRefresh}
            disabled={isRefreshing}
            aria-busy={isRefreshing}
            aria-label={isRefreshing ? ti('portfolio.refresh.ariaUpdating') : ti('portfolio.refresh.ariaUpdate')}
            title={ti('portfolio.refresh.title')}
            className="h-11 w-11 shrink-0 border-gray-600 text-gray-200 hover:bg-gray-700 sm:h-9 sm:w-9"
        >
            <RefreshCw aria-hidden="true" className={isRefreshing ? 'h-4 w-4 animate-spin' : 'h-4 w-4'} />
        </Button>
    );
}
