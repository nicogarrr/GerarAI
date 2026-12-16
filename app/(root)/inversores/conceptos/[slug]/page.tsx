import type { Metadata } from "next";
import { ArrowLeft } from "lucide-react";
import Link from "next/link";
import { notFound } from "next/navigation";
import { getLocale, getT } from "@/lib/i18n/server";
import { INVESTOR_NAMES } from "../concepts";
import { conceptsFor } from "../concepts-i18n";
import { OptionPayoff } from "../OptionPayoff";
import { StrategiesGuide } from "@/components/options/StrategiesGuide";
import { PortfolioOptionsPanel } from "@/components/options/PortfolioOptionsPanel";
import { safeHttpUrl } from '@/lib/safe-http-url';

type Props = {
  params: Promise<{ slug: string }>;
  searchParams?: Promise<{ posicion?: string }>;
};
export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const { slug } = await params;
  const t = await getT();
  return {
    title:
      conceptsFor(await getLocale()).find((item) => item.slug === slug)?.title ??
      t('investors.concepts.notFound'),
  };
}
export default async function ConceptPage({ params, searchParams }: Props) {
  const { slug } = await params;
  const posicion = (await searchParams)?.posicion;
  const t = await getT();
  const concept = conceptsFor(await getLocale()).find((item) => item.slug === slug);
  if (!concept) notFound();
  return (
    <main
      id="content"
      tabIndex={-1}
      className="mx-auto flex w-full min-w-0 max-w-3xl flex-col gap-8 overflow-x-clip"
    >
      <header className="flex flex-col gap-3">
        <Link
          className="inline-flex min-h-11 self-start items-center gap-2 text-sm text-teal-300 hover:underline md:hidden"
          href="/inversores/conceptos"
        >
          <ArrowLeft aria-hidden="true" className="size-4" />
          {t('investors.concepts.title')}
        </Link>
        <h1 className="text-3xl font-semibold text-gray-100">
          {concept.title}
        </h1>
        <p className="text-base text-gray-400">{concept.summary}</p>
      </header>
      <p className="text-sm leading-7 text-gray-300">{concept.body}</p>
      {slug === "opciones" ? (
        <>
          <OptionPayoff />
          <StrategiesGuide />
          <PortfolioOptionsPanel selectedSymbol={posicion} />
        </>
      ) : null}
      <section className="flex flex-col gap-3">
        <h2 className="text-lg font-medium text-gray-100">{t('investors.concepts.application')}</h2>
        <p className="text-sm leading-7 text-gray-300">{concept.application}</p>
      </section>
      <section className="flex flex-col gap-3">
        <h2 className="text-lg font-medium text-gray-100">{t('investors.concepts.risk')}</h2>
        <p className="text-sm leading-7 text-gray-300">{concept.risk}</p>
      </section>
      <p className="text-xs text-gray-500">
        {t('investors.concepts.editorial')} ·{" "}
        <a
          className="text-teal-300 hover:underline"
          href={safeHttpUrl(concept.source.url) ?? undefined}
          rel="noreferrer"
          target="_blank"
        >
          {concept.source.title}
        </a>
      </p>
      {concept.investors.map((investor) => (
        <Link
          className="text-sm text-teal-300 hover:underline"
          href={`/inversores/${investor}`}
          key={investor}
        >
          {t('investors.concepts.viewInvestor', { name: INVESTOR_NAMES[investor] ?? investor })}
        </Link>
      ))}
    </main>
  );
}
