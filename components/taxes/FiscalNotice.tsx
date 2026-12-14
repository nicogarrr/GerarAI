import { InfoTip } from '@/components/ui/info-tip';

/**
 * Aviso legal de /taxes tras la viñeta (i) junto al título: el texto íntegro
 * (con las fuentes AEAT) queda a un toque/tecla, fuera de la vista por
 * defecto, en vez del bloque amarillo fijo que empujaba el contenido.
 */
const AEAT_MANUAL_2025 = 'https://sede.agenciatributaria.gob.es/Sede/Ayuda/25Manual/100.html';
const AEAT_MODELO_100 = 'https://sede.agenciatributaria.gob.es/Sede/procedimientos/G229.shtml';

export default function FiscalNotice({ title, body, sourcesLabel, manualLabel, modeloLabel }: {
    title: string; body: string; sourcesLabel?: string; manualLabel?: string; modeloLabel?: string;
}) {
    return (
        <span data-testid="fiscal-notice">
            <InfoTip label={title}>
                <p className="font-semibold text-gray-100">{title}</p>
                <p>{body}</p>
                {sourcesLabel && manualLabel && modeloLabel ? (
                    <p>
                        {sourcesLabel}{' '}
                        <a href={AEAT_MANUAL_2025} target="_blank" rel="noopener noreferrer" className="font-medium text-teal-300 underline underline-offset-4 hover:text-teal-200">{manualLabel}</a>
                        {' · '}
                        <a href={AEAT_MODELO_100} target="_blank" rel="noopener noreferrer" className="font-medium text-teal-300 underline underline-offset-4 hover:text-teal-200">{modeloLabel}</a>
                    </p>
                ) : null}
            </InfoTip>
        </span>
    );
}
