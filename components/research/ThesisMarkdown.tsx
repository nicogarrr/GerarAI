import type { Locale } from '@/lib/i18n/locale';
import { translateMessage } from '@/lib/i18n/translate';
import { cleanThesisMarkdown } from '@/lib/research/thesis-text';
import { thesisCodeLabel } from '@/lib/research/thesis-code-label';
import { markdownComponents } from '@/components/research/MarkdownComponents';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';

/**
 * Memorando de la tesis renderizado como markdown formateado (antes se
 * pintaba el texto crudo con pipes y almohadillas en un <pre>). Solo
 * markdown seguro: react-markdown no ejecuta HTML en crudo. Las tablas
 * GFM se envuelven para scroll horizontal en móvil.
 */
export default function ThesisMarkdown({ content, locale = 'es' }: { content: string; locale?: Locale }) {
  return (
    <div className="min-w-0 max-w-full [overflow-wrap:anywhere] rounded-lg border border-gray-800 bg-black/20 p-4 text-sm leading-6 text-gray-300">
      <ReactMarkdown remarkPlugins={[remarkGfm]} components={{
        ...markdownComponents,
        a: ({ node: _node, children, ...props }) => (
          <a className="break-words text-teal-400 underline" target="_blank" rel="noopener noreferrer" {...props}>
            {typeof children === 'string' && /^https?:\/\//.test(children) ? translateMessage(locale, 'researchShared.memoText.source') : children}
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
