import { safeHttpUrl } from '@/components/research/ClaimEvidenceList';
import Link from "next/link";
import { type LetterDoc } from "../cartas/letters";
import { Pagination, paginate } from "./Pagination";
import { investorLetters } from "../cartas/investor-letters";
import { getFormat, getT } from "@/lib/i18n/server";

export async function InvestorLetters({
  slug,
  documents,
  unavailable,
  pagina,
  publicLetters = [],
}: {
  slug: string;
  documents: LetterDoc[];
  unavailable?: boolean;
  pagina?: string;
  publicLetters?: { title: string; date: string; url: string }[];
}) {
  const t = await getT();
  const { na, formatMarketDate } = await getFormat();
  const letters = investorLetters(slug, documents);
  const paged = paginate(letters, pagina, 12);
  const sources = publicLetters.flatMap((source) => {
    const href = safeHttpUrl(source.url);
    return href ? [{ ...source, href }] : [];
  });
  return (
    <>
    <section
      aria-labelledby="investor-letters-title"
      className="flex flex-col gap-4 border-t border-gray-800 pt-6"
    >
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2
          id="investor-letters-title"
          className="text-xl font-semibold text-gray-100"
        >
          {t('investors.investorLetters.title')}
        </h2>
      </div>
      {unavailable ? (
        <p role="status" className="text-sm text-gray-400">
          {t('investors.investorLetters.unavailable')}
        </p>
      ) : letters.length === 0 ? (
        <p className="text-sm text-gray-500">
          {t('investors.investorLetters.none')}
        </p>
      ) : (
        <ul className="divide-y divide-gray-800">
          {paged.items.map((letter) => {
            const sourceHref = safeHttpUrl(letter.source_url);
            return (
              <li
                className="flex flex-wrap justify-between gap-2 py-3"
                key={letter.id}
              >
                <Link
                  className="inline-flex min-h-11 min-w-0 items-center break-words text-sm text-gray-200 hover:text-teal-300"
                  href={`/inversores/cartas/${letter.id}?inversor=${encodeURIComponent(slug)}`}
                >
                  {letter.title}
                </Link>
                <span className="text-xs text-gray-500">
                  {letter.publication_date ? formatMarketDate(letter.publication_date) : na}
                  {sourceHref ? <a className="ml-3 inline-flex min-h-11 items-center text-teal-300" href={sourceHref} target="_blank" rel="noreferrer">{t('investors.investorLetters.originalSource')}</a> : <span> · {t('investors.investorLetters.sourceNa')}</span>}
                </span>
              </li>
            );
          })}
        </ul>
      )}
      <Pagination basePath={`/inversores/${slug}`} page={paged.page} total={paged.total} params={{ vista: "cartas" }} />
    </section>
    {sources.length > 0 ? <section aria-labelledby="investor-public-sources-title" className="flex flex-col gap-3 border-t border-gray-800 pt-6">
      <h2 id="investor-public-sources-title" className="text-xl font-semibold text-gray-100">{t('investors.investorLetters.publicSources')}</h2>
      <ul className="divide-y divide-gray-800">
        {sources.map((source) => <li key={source.url} className="flex flex-wrap justify-between gap-2 py-3 text-sm">
          <a className="text-teal-300" href={source.href} target="_blank" rel="noreferrer">{source.title} · {t('investors.investorLetters.originalSource')}</a>
          <span className="text-xs text-gray-500">{source.date ? formatMarketDate(source.date) : na}</span>
        </li>)}
      </ul>
    </section> : null}
    </>
  );
}
