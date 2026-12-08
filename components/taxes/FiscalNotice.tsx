import { Scale } from 'lucide-react';

/** Aviso fijo de /taxes: siempre visible, también sin informe generado. */
export default function FiscalNotice({ title, body }: { title: string; body: string }) {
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
            </div>
        </aside>
    );
}
