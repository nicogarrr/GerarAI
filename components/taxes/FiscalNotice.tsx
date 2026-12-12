import { Scale } from 'lucide-react';

/** Aviso fijo de /taxes: siempre visible, también sin informe generado. */
const AEAT_MANUAL_2025 = 'https://sede.agenciatributaria.gob.es/Sede/Ayuda/25Manual/100.html';
const AEAT_MODELO_100 = 'https://sede.agenciatributaria.gob.es/Sede/procedimientos/G229.shtml';

export default function FiscalNotice({ title, body, sourcesLabel, manualLabel, modeloLabel }: {
    title: string; body: string; sourcesLabel?: string; manualLabel?: string; modeloLabel?: string;
}) {
    return (
        <aside
            role="note"
            aria-label={title}
            data-testid="fiscal-notice"
            className="flex gap-3 rounded-lg border border-amber-500/40 bg-amber-500/10 px-4 py-3 text-sm text-amber-100"
        >
            <Scale className="mt-0.5 h-4 w-4 shrink-0 text-amber-300" aria-hidden="true" />
            <div>
                <p className="font-semibold">{title}</p>
                <p className="mt-1 text-amber-100/90">{body}</p>
                {sourcesLabel && manualLabel && modeloLabel ? (
                    <p className="mt-2 text-amber-100/80">
                        {sourcesLabel}{' '}
                        <a href={AEAT_MANUAL_2025} target="_blank" rel="noopener noreferrer" className="underline">{manualLabel}</a>
                        {' · '}
                        <a href={AEAT_MODELO_100} target="_blank" rel="noopener noreferrer" className="underline">{modeloLabel}</a>
                    </p>
                ) : null}
            </div>
        </aside>
    );
}
