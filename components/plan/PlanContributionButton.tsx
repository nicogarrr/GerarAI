'use client';

import dynamic from 'next/dynamic';
import { createContext, useContext, useState } from 'react';
import { PiggyBank } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { useT } from '@/lib/i18n/client';

// Mismo patrón que PlanSetupButton: botón plano idéntico hasta el primer
// clic; después, el diálogo real (chunk diferido) montado ya abierto. El
// `loading` repite el botón deshabilitado con aria-busy (etiqueta por
// contexto) para que el clic táctil sin hover no deje un hueco un frame.
const loadPlanContributionDialog = () => import('./PlanContributionDialog');
const ContributionTriggerLabel = createContext('');

function ContributionLoadingButton() {
    const label = useContext(ContributionTriggerLabel);
    return (
        <Button type="button" className="h-auto min-h-[44px] gap-2 whitespace-normal py-2 text-center" disabled aria-busy="true">
            <PiggyBank className="h-4 w-4" aria-hidden="true" />
            {label}
        </Button>
    );
}

const PlanContributionDialog = dynamic(loadPlanContributionDialog, { loading: ContributionLoadingButton });

type Props = {
    defaultAmount?: number | null;
    defaultCurrency?: string | null;
};

export default function PlanContributionButton({ defaultAmount, defaultCurrency }: Props) {
    const t = useT();
    const [armed, setArmed] = useState(false);
    const label = t('plan.contribution.trigger');
    if (armed) {
        return (
            <ContributionTriggerLabel.Provider value={label}>
                <PlanContributionDialog defaultAmount={defaultAmount} defaultCurrency={defaultCurrency} initiallyOpen />
            </ContributionTriggerLabel.Provider>
        );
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
            {label}
        </Button>
    );
}
