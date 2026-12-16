'use client';

import { useEffect, useRef, useState } from 'react';
import { Braces, Code2, Copy, Download, Sheet } from 'lucide-react';

import { useT } from '@/lib/i18n/client';
import { downloadCsv } from '@/lib/export/download-csv';
import {
    blockCurlSnippet,
    blockToCsv,
    blockToJson,
    blockToMarkdown,
    blockToTsv,
    type DataBlock,
} from '@/lib/export/block-data';

type Copied = 'api' | 'sheets' | 'llm' | 'json' | null;

/**
 * Botones por bloque de datos (estilo ROIC): API (copia el curl de la API
 * pública), Sheets (copia TSV para pegar), CSV (descarga) y Copiar para
 * LLM (Markdown o JSON con fuente, fecha y ruta de API).
 */
export default function BlockDataActions({
    block,
    filename,
}: {
    block: DataBlock;
    filename: string;
}) {
    const t = useT();
    const [copied, setCopied] = useState<Copied>(null);
    const [failed, setFailed] = useState(false);
    const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

    useEffect(() => () => {
        if (timer.current) clearTimeout(timer.current);
    }, []);

    async function copy(kind: Exclude<Copied, null>, text: string) {
        try {
            await navigator.clipboard.writeText(text);
            setFailed(false);
            setCopied(kind);
        } catch {
            setCopied(null);
            setFailed(true);
        }
        if (timer.current) clearTimeout(timer.current);
        timer.current = setTimeout(() => {
            setCopied(null);
            setFailed(false);
        }, 2500);
    }

    const buttonClass =
        'inline-flex min-h-11 items-center gap-1.5 rounded-lg border border-gray-700 bg-surface-1 px-2.5 text-xs font-medium text-gray-300 transition-colors hover:border-teal-500/50 hover:text-teal-300 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-teal-300';
    const label = (kind: Exclude<Copied, null>, text: string) =>
        copied === kind ? t('researchShared.blockActions.copied') : text;

    return (
        <div className="flex flex-wrap items-center gap-1.5" data-testid="block-data-actions">
            <button type="button" className={buttonClass}
                title={t('researchShared.blockActions.apiHint')}
                onClick={() => copy('api', blockCurlSnippet(block))}>
                <Code2 aria-hidden="true" className="h-3.5 w-3.5" />
                {label('api', t('researchShared.blockActions.api'))}
            </button>
            <button type="button" className={buttonClass}
                title={t('researchShared.blockActions.sheetsHint')}
                onClick={() => copy('sheets', blockToTsv(block))}>
                <Sheet aria-hidden="true" className="h-3.5 w-3.5" />
                {label('sheets', t('researchShared.blockActions.sheets'))}
            </button>
            <button type="button" className={buttonClass}
                onClick={() => downloadCsv(blockToCsv(block), filename)}>
                <Download aria-hidden="true" className="h-3.5 w-3.5" />
                {t('researchShared.blockActions.csv')}
            </button>
            <button type="button" className={buttonClass}
                title={t('researchShared.blockActions.llmHint')}
                onClick={() => copy('llm', blockToMarkdown(block, t))}>
                <Copy aria-hidden="true" className="h-3.5 w-3.5" />
                {label('llm', t('researchShared.blockActions.llm'))}
            </button>
            <button type="button" className={buttonClass}
                title={t('researchShared.blockActions.jsonHint')}
                onClick={() => copy('json', blockToJson(block))}>
                <Braces aria-hidden="true" className="h-3.5 w-3.5" />
                {label('json', t('researchShared.blockActions.json'))}
            </button>
            <span aria-live="polite" className="text-xs text-gray-400">
                {failed ? t('researchShared.blockActions.copyFailed') : ''}
            </span>
        </div>
    );
}
