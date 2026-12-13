import type { Metadata } from "next";
import { ArrowLeft } from "lucide-react";
import IntentLink from "@/components/layout/IntentLink";
import { getLocale, getT } from "@/lib/i18n/server";
import { i18nPageTitle } from "@/lib/i18n/metadata";
import { conceptsFor } from "./concepts-i18n";
import { Pagination, paginate } from "../_components/Pagination";

export async function generateMetadata(): Promise<Metadata> {
    return i18nPageTitle('investors.concepts.metaTitle');
}

export default async function ConceptsPage({
  searchParams,
}: {
  searchParams: Promise<{ pagina?: string }>;
}) {
  const { pagina } = await searchParams;
  const t = await getT();
  const paged = paginate(conceptsFor(await getLocale()), pagina, 12);
  return (
    <main
      id="content"
      tabIndex={-1}
      className="mx-auto flex w-full min-w-0 max-w-5xl flex-col gap-8 overflow-x-clip"
    >
      <header className="flex flex-col items-start gap-1">
        <IntentLink
          className="inline-flex min-h-11 items-center gap-2 text-sm text-teal-300 hover:underline md:hidden"
          href="/inversores/aprender"
        >
          <ArrowLeft aria-hidden="true" className="size-4" />
          {t('nav.items.aprender')}
        </IntentLink>
        <h1 className="text-3xl font-semibold text-gray-100">{t('investors.concepts.title')}</h1>
      </header>
      <ul className="grid min-w-0 grid-cols-1 gap-4 sm:grid-cols-2">
        {paged.items.map((concept) => (
          <li key={concept.slug}>
            <IntentLink
              className="flex h-full flex-col gap-3 rounded-2xl border border-gray-800 bg-surface-1 p-6 hover:border-gray-600"
              href={`/inversores/conceptos/${concept.slug}`}
            >
              <h2 className="text-lg font-medium text-gray-100">
                {concept.title}
              </h2>
              <p className="text-sm text-gray-400">{concept.summary}</p>
              <span className="text-xs text-gray-500">
                {concept.source.title}
              </span>
            </IntentLink>
          </li>
        ))}
      </ul>
      <Pagination
        basePath="/inversores/conceptos"
        page={paged.page}
        total={paged.total}
      />
    </main>
  );
}
