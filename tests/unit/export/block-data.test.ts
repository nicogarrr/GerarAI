import { describe, expect, it } from 'vitest';

import {
    blockCurlSnippet,
    blockToCsv,
    blockToJson,
    blockToMarkdown,
    blockToTsv,
    type DataBlock,
} from '@/lib/export/block-data';

const block: DataBlock = {
    title: 'Valoración · ACME',
    headers: ['Métrica', 'Valor'],
    rows: [
        ['ticker', 'ACME'],
        ['valor_justo', 120.5],
        ['=formula', 'a|b'],
        ['sin_dato', null],
    ],
    source: 'GerarAI · tesis publicada v3',
    asOf: '2026-12-15',
    apiPath: '/api/v1/companies/ACME/valuation',
};

describe('bloque de datos estilo ROIC', () => {
    it('TSV para Sheets sin fórmulas vivas ni tabuladores internos', () => {
        const tsv = blockToTsv(block);
        expect(tsv).toContain('Métrica\tValor');
        expect(tsv).toContain("'=formula\ta|b");
        expect(tsv).toContain('sin_dato\t');
    });

    it('CSV con el escape anti-fórmula compartido', () => {
        expect(blockToCsv(block)).toContain("'=formula");
    });

    it('Markdown para LLM con fuente, fecha y ruta de API', () => {
        const markdown = blockToMarkdown(block);
        expect(markdown).toContain('## Valoración · ACME');
        expect(markdown).toContain('| valor_justo | 120.5 |');
        expect(markdown).toContain('a\\|b');
        expect(markdown).toContain('Fuente: GerarAI · tesis publicada v3 · Datos a 2026-12-15');
        expect(markdown).toContain('https://gerarai.es/api/v1/companies/ACME/valuation');
    });

    it('JSON con metadatos y filas como objetos', () => {
        const parsed = JSON.parse(blockToJson(block));
        expect(parsed.source).toContain('GerarAI');
        expect(parsed.api_path).toBe('/api/v1/companies/ACME/valuation');
        expect(parsed.rows[1]).toEqual({ Métrica: 'valor_justo', Valor: 120.5 });
        expect(parsed.rows[3].Valor).toBeNull();
    });

    it('curl con la clave por variable, nunca en la URL', () => {
        const curl = blockCurlSnippet(block);
        expect(curl).toContain('Authorization: Bearer $GERARAI_API_KEY');
        expect(curl).toContain('https://gerarai.es/api/v1/companies/ACME/valuation');
        expect(curl).not.toContain('gerar_live_');
    });
});
