import type { Locale } from '@/lib/i18n/locale';
import { translateMessage } from '@/lib/i18n/translate';
import { cleanThesisMarkdown } from '@/lib/research/thesis-text';
import { thesisCodeLabel } from '@/lib/research/thesis-code-label';
import { markdownComponents } from '@/components/research/MarkdownComponents';
import { MarkdownTableRegion } from '@/components/research/MarkdownTableRegion';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';

/**
 * Memorando de la tesis renderizado como markdown formateado (antes se
 * pintaba el texto crudo con pipes y almohadillas en un <pre>). Solo
 * markdown seguro: react-markdown no ejecuta HTML en crudo.
 *
 * Lectura móvil (360-390 px): cuerpo a 16 px/1,75 (antes 14 px), citas como
 * chips táctiles de ≥44 px y tablas a 14 px dentro de su región con scroll
 * horizontal propio (sin desbordar la página ni encoger la tabla a 12 px).
 */
export default function ThesisMarkdown({ content, locale = 'es' }: { content: string; locale?: Locale }) {
  return (
    <div className="min-w-0 max-w-full [overflow-wrap:anywhere] rounded-lg border border-gray-800 bg-black/20 p-4 text-base leading-7 text-gray-200">
      <ReactMarkdown remarkPlugins={[remarkGfm]} components={{
        ...markdownComponents,
        h2: ({ node: _node, ...props }) => (
          <h2 className="mb-2 mt-5 border-b border-gray-800 pb-1 text-lg font-semibold text-gray-100 first:mt-0" {...props} />
        ),
        h3: ({ node: _node, ...props }) => (
          <h3 className="mb-1.5 mt-4 text-base font-semibold text-gray-100" {...props} />
        ),
        h4: ({ node: _node, ...props }) => (
          <h4 className="mb-1 mt-3 text-base font-semibold text-gray-100" {...props} />
        ),
        table: ({ node: _node, ...props }) => (
          <MarkdownTableRegion>
            <table className="w-full min-w-[480px] border-collapse text-sm leading-6 [overflow-wrap:normal]" {...props} />
          </MarkdownTableRegion>
        ),
        th: ({ node: _node, ...props }) => (
          <th scope="col" className="border-b border-gray-700 px-3 py-2 text-left font-semibold text-gray-200" {...props} />
        ),
        td: ({ node: _node, ...props }) => (
          <td className="border-b border-gray-800/60 px-3 py-2 align-top text-gray-300" {...props} />
        ),
        a: ({ node: _node, children, ...props }) => (
          <a className="mx-0.5 inline-flex min-h-11 min-w-11 max-w-[calc(100%_-_0.25rem)] items-center justify-center rounded-lg border border-teal-900 bg-teal-950/30 px-2.5 py-2 align-middle text-sm font-medium text-teal-300 underline decoration-teal-800 underline-offset-2" target="_blank" rel="noopener noreferrer" {...props}>
            <span className="min-w-0 [overflow-wrap:anywhere]">
              {typeof children === 'string' && /^https?:\/\//.test(children) ? translateMessage(locale, 'researchShared.memoText.source') : children}
            </span>
          </a>
        ),
        code: ({ node: _node, className, children, ...props }) => (
          <code className={`rounded bg-gray-800 px-1 py-0.5 font-mono text-[0.85em] text-gray-200 ${className ?? ''}`} {...props}>
            {!className && typeof children === 'string' ? thesisCodeLabel(children, locale) : children}
          </code>
        ),
      }}>
        {cleanThesisMarkdown(content, locale)}
      </ReactMarkdown>
    </div>
  );
}
