'use client';

import { DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import type { AlertAnalysisRead } from '@/lib/actions/alerts.actions';
import { useT } from '@/lib/i18n/client';

const SECTION_LABEL_KEYS: Record<string, string> = {
    facts: 'alerts.triggered.analysisSectionFacts',
    insufficient_data: 'alerts.triggered.analysisSectionInsufficient',
    second_order: 'alerts.triggered.analysisSectionSecondOrder',
    why_it_matters: 'alerts.triggered.analysisWhyTitle',
};

export default function AlertAnalysisDialogContent({
    heading,
    summary,
    whyItMatters,
    analysisLoading,
    analysisError,
    analysisData,
}: {
    heading: string;
    /** Qué ha pasado, en una línea (la misma de la tarjeta). */
    summary: string;
    /** Por qué importa, derivado de los datos de la propia alerta:
     *  se pinta siempre, exista o no análisis del servidor, para que
     *  el panel nunca abra vacío. */
    whyItMatters: string[];
    analysisLoading: boolean;
    analysisError: string | null;
    analysisData: AlertAnalysisRead | null;
}) {
    const ti = useT();
    const versions = analysisData?.versions ?? [];
    return (
        <DialogContent className="surface-card bg-surface-1 border-gray-700 max-h-[90dvh] overflow-y-auto w-[calc(100vw-2rem)] sm:max-w-lg">
            <DialogHeader>
                <DialogTitle className="text-gray-100">{ti('alerts.triggered.analysisTitle')}</DialogTitle>
                <DialogDescription className="text-gray-400">
                    {heading}
                </DialogDescription>
            </DialogHeader>
            <div className="space-y-4 mt-2">
                {summary ? (
                    <p className="text-sm font-medium leading-snug text-gray-100">{summary}</p>
                ) : null}
                {whyItMatters.length > 0 ? (
                    <div className="space-y-1.5">
                        <p className="text-sm font-semibold text-gray-300">
                            {ti('alerts.triggered.analysisWhyTitle')}
                        </p>
                        <ul className="list-disc space-y-1 pl-4 text-sm text-gray-200">
                            {whyItMatters.map((line, idx) => (
                                <li key={idx}>{line}</li>
                            ))}
                        </ul>
                    </div>
                ) : null}
                {analysisLoading ? (
                    <p className="text-sm text-gray-400">{ti('alerts.triggered.analysisLoading')}</p>
                ) : analysisError ? (
                    <p role="alert" className="text-sm text-gray-400">{analysisError}</p>
                ) : versions.length === 0 ? (
                    <p className="text-sm text-gray-400">{ti('alerts.triggered.analysisEmpty')}</p>
                ) : (
                    <div className="space-y-4">
                        {versions.map((version) => (
                            <div key={version.id} className="space-y-3 rounded-lg border border-gray-700/60 bg-surface-2 p-3">
                                {version.sections.length === 0 && version.citations.length === 0 ? (
                                    <p className="text-sm text-gray-400">
                                        {version.status === 'pending'
                                            ? ti('alerts.triggered.analysisPending')
                                            : ti('alerts.triggered.analysisEmpty')}
                                    </p>
                                ) : null}
                                {version.sections.map((section, idx) => (
                                    <div key={`${version.id}-${section.key}-${idx}`} className="space-y-1">
                                        <p className="text-sm font-semibold text-gray-300">
                                            {SECTION_LABEL_KEYS[section.key]
                                                ? ti(SECTION_LABEL_KEYS[section.key] as Parameters<typeof ti>[0])
                                                : section.key}
                                        </p>
                                        <p className="text-sm text-gray-200 whitespace-pre-wrap">{section.body}</p>
                                    </div>
                                ))}
                                {version.citations.length > 0 ? (
                                    <div className="space-y-1.5 border-t border-gray-700/60 pt-2">
                                        <p className="text-sm font-semibold text-gray-300">
                                            {ti('alerts.triggered.analysisCitations')}
                                        </p>
                                        {version.citations.map((citation) => (
                                            <div key={citation.id} className="text-sm text-gray-200 space-y-0.5">
                                                <p className="font-medium text-teal-300">
                                                    {citation.source} · {citation.as_of}
                                                </p>
                                                <p className="text-gray-400">{citation.excerpt}</p>
                                                {/^https?:\/\//i.test(citation.url) ? (
                                                    <a
                                                        href={citation.url}
                                                        rel="noopener noreferrer"
                                                        target="_blank"
                                                        className="inline-flex min-h-[44px] items-center text-teal-400 hover:underline sm:min-h-0"
                                                    >
                                                        {ti('alerts.triggered.openDocument')}
                                                    </a>
                                                ) : null}
                                            </div>
                                        ))}
                                    </div>
                                ) : null}
                                {version.missing_data.length > 0 ? (
                                    <div className="space-y-1 border-t border-gray-700/60 pt-2">
                                        <p className="text-sm font-semibold text-gray-300">
                                            {ti('alerts.triggered.analysisMissingData')}
                                        </p>
                                        <ul className="list-disc pl-4 text-sm text-gray-300 space-y-0.5">
                                            {version.missing_data.map((entry, idx) => (
                                                <li key={idx}>{entry}</li>
                                            ))}
                                        </ul>
                                    </div>
                                ) : null}
                            </div>
                        ))}
                    </div>
                )}
            </div>
        </DialogContent>
    );
}
