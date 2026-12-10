'use client';

import dynamic from 'next/dynamic';
import { useState } from 'react';
import { Target } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { useT } from '@/lib/i18n/client';

// El formulario de plan (Dialog radix, buscador de ticker, reparto) solo hace
// falta al abrirlo. Hasta el primer clic se pinta un botón plano idéntico al
// gatillo del diálogo; al hacer clic se monta el diálogo real (chunk diferido)
// ya abierto, en el mismo sitio, y el botón pasa a ser su gatillo.
const loadPlanSetupDialog = () => import('./PlanSetupDialog');
const PlanSetupDialog = dynamic(loadPlanSetupDialog, { loading: () => null });

type Props = {
    triggerLabel?: string;
    initial?: React.ComponentProps<typeof PlanSetupDialog>['initial'];
    onSaved?: () => void;
};

export default function PlanSetupButton({ triggerLabel, initial, onSaved }: Props) {
    const t = useT();
    const [armed, setArmed] = useState(false);
    if (armed) {
        return <PlanSetupDialog triggerLabel={triggerLabel} initial={initial} onSaved={onSaved} initiallyOpen />;
    }
    return (
        <Button
            type="button"
            className="gap-2"
            onPointerEnter={() => void loadPlanSetupDialog()}
            onFocus={() => void loadPlanSetupDialog()}
            onClick={() => setArmed(true)}
        >
            <Target className="h-4 w-4" />
            {triggerLabel ?? t('plan.setup.trigger')}
        </Button>
    );
}
