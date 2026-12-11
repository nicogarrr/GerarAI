import type { ReactNode } from 'react';
import { DeferredResearchSection } from '@/components/research/DeferredResearchSection';
import { SectionLoadError } from '@/components/research/sections/SectionLoadError';
import type { Locale } from '@/lib/i18n/locale';

/** The documents workspace can fail without hiding other sources on this tab. */
export function ResearchDocumentsSection({ locale, title, build }: {
  locale: Locale;
  title: string;
  build: () => Promise<ReactNode>;
}) {
  return <DeferredResearchSection build={build} onError={() => (
    <SectionLoadError locale={locale} title={title} />
  )} />;
}
