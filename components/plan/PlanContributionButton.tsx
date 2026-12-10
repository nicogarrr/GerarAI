'use client';

import dynamic from 'next/dynamic';
import { useState } from 'react';
import { PiggyBank } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { useT } from '@/lib/i18n/client';

// Mismo patrón que PlanSetupButton: botón plano idéntico hasta el primer
// clic; después, el diálogo real (chunk diferido) montado ya abierto.
const loadPlanContributionDialog = () => import('./PlanContributionDialog');
const PlanContributionDialog = dynamic(loadPlanContributionDialog, { loading: () => null });

type Props = {
    defaultAmount?: number | null;
    defaultCurrency?: string | null;
};

export default function PlanContributionButton({ defaultAmount, defaultCurrency }: Props) {
    const t = useT();
    const [armed, setArmed] = useState(false);
    if (armed) {
        return <PlanContributionDialog defaultAmount={defaultAmount} defaultCurrency={defaultCurrency} initiallyOpen />;
    }
    return (
        <Button
            type="button"
            className="h-auto min-h-[44px] gap-2 whitespace-normal py-2 text-center"
            onPointerEnter={() => void loadPlanContributionDialog()}
            onFocus={() => void loadPlanContributionDialog()}
            onClick={() => setArmed(true)}
        >
            <PiggyBank className="h-4 w-4" aria-hidden="true" />
            {t('plan.contribution.trigger')}
        </Button>
    );
}
