'use client';

import { DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import type { AlertAnalysisRead } from '@/lib/actions/alerts.actions';
import { useT } from '@/lib/i18n/client';

export default function AlertAnalysisDialogContent({
    heading,
    analysisLoading,
    analysisError,
    analysisData,
}: {
    heading: string;
    analysisLoading: boolean;
    analysisError: string | null;
    analysisData: AlertAnalysisRead | null;
}) {
    const ti = useT();
    return (
        <DialogContent className="surface-card bg-surface-1 border-gray-700 max-h-[90dvh] overflow-y-auto w-[calc(100vw-2rem)] sm:max-w-lg">
            <DialogHeader>
                <DialogTitle className="text-gray-100">{ti('alerts.triggered.analysisTitle')}</DialogTitle>
                <DialogDescription className="text-gray-400">
                    {heading}
                </DialogDescription>
            </DialogHeader>
            <div className="space-y-4 mt-2">
                {analysisLoading ? (
                    <p className="text-sm text-gray-400">{ti('alerts.triggered.analysisLoading')}</p>
                ) : analysisError ? (
                    <p role="alert" className="text-sm text-gray-400">{analysisError}</p>
                ) : !analysisData || analysisData.versions.length === 0 ? (
                    <p className="text-sm text-gray-400">{ti('alerts.triggered.analysisEmpty')}</p>
                ) : (
                    <div className="space-y-4">
                        {analysisData.versions.map((version) => (
                            <div key={version.id} className="space-y-3 rounded-lg border border-gray-700/60 bg-surface-2 p-3">
                                {version.sections.map((section, idx) => (
                                    <div key={`${version.id}-${section.key}-${idx}`} className="space-y-1">
                                        <p className="text-sm font-semibold text-gray-300">
                                            {section.key}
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
