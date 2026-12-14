import { TriangleAlert } from 'lucide-react';
import type { ReactNode } from 'react';
import { MethodologyDisclosure } from '@/components/ui/methodology-disclosure';
import type { ResearchValuation } from '@/lib/actions/research.actions';
import type { Locale } from '@/lib/i18n/locale';
import { baseAssumptionsText, scenarioWarningLines } from '@/lib/research/valuation-display';

/** Un aviso o el origen del WACC importa también con la metodología cerrada.
 * La traza es la del resultado persistido, no la del editor de supuestos. */
export function ValuationEvidence({ trace, locale, children }: {
  trace: ResearchValuation['trace'] | null | undefined;
  locale: Locale;
  children: ReactNode;
}) {
  const assumptions = baseAssumptionsText(trace, locale);
  const warnings = scenarioWarningLines(trace, locale);
  return (
    <div className="min-w-0 space-y-3 text-sm leading-5 text-gray-300">
      {warnings.length ? (
        <ul role="list" className="space-y-2">
          {warnings.map((line, index) => (
            <li key={index} className="relative pl-6">
              <TriangleAlert className="absolute left-0 top-0.5 size-4" aria-hidden="true" />
              {line}
            </li>
          ))}
        </ul>
      ) : null}
      {assumptions ? (
        <p className="border-l-2 border-teal-700 pl-3">{assumptions}</p>
      ) : null}
      <MethodologyDisclosure>{children}</MethodologyDisclosure>
    </div>
  );
}
