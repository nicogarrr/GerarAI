'use client';

import dynamic from 'next/dynamic';
import { createContext, useContext, useState } from 'react';
import { Target } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { useT } from '@/lib/i18n/client';

// El formulario de plan (Dialog radix, buscador de ticker, reparto) solo hace
// falta al abrirlo. Hasta el primer clic se pinta un botón plano idéntico al
// gatillo del diálogo; al hacer clic se monta el diálogo real (chunk diferido)
// ya abierto, en el mismo sitio, y el botón pasa a ser su gatillo.
// Mientras el chunk baja (clic táctil sin hover previo) el `loading` pinta el
// mismo botón deshabilitado con aria-busy: nada desaparece ni salta un frame.
// La etiqueta viaja por contexto para no crear componentes en render.
const loadPlanSetupDialog = () => import('./PlanSetupDialog');
const SetupTriggerLabel = createContext('');

function SetupLoadingButton() {
    const label = useContext(SetupTriggerLabel);
    return (
        <Button type="button" className="gap-2" disabled aria-busy="true">
            <Target className="h-4 w-4" />
            {label}
        </Button>
    );
}

const PlanSetupDialog = dynamic(loadPlanSetupDialog, { loading: SetupLoadingButton });

type Props = {
    triggerLabel?: string;
    initial?: React.ComponentProps<typeof PlanSetupDialog>['initial'];
    onSaved?: () => void;
};

export default function PlanSetupButton({ triggerLabel, initial, onSaved }: Props) {
    const t = useT();
    const [armed, setArmed] = useState(false);
    const label = triggerLabel ?? t('plan.setup.trigger');
    if (armed) {
        return (
            <SetupTriggerLabel.Provider value={label}>
                <PlanSetupDialog triggerLabel={triggerLabel} initial={initial} onSaved={onSaved} initiallyOpen />
            </SetupTriggerLabel.Provider>
        );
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
            {label}
        </Button>
    );
}
