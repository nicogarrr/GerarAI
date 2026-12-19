import type { Metadata } from "next";
import { notFound } from "next/navigation";

import BackendOffline from "@/components/system/BackendOffline";
import {
  getInvestor,
  getInvestors,
  getInvestorPortfolio,
} from "@/lib/actions/investors.actions";
import { isBackendUnavailableError } from "@/lib/backend-offline";
import { AppError } from "@/lib/types/errors";
import { getT } from "@/lib/i18n/server";
import { getKnowledgeLetters } from "@/lib/actions/research-tools.actions";
import { Portfolio } from "../_components/Portfolio";
import { InvestorLetters } from "../_components/InvestorLetters";
import { InvestorSelector } from "../_components/InvestorSelector";
import { InvestorViewSelector } from "../_components/InvestorViewSelector";
import { VIEWS } from "../_components/investor-views";
import { InvestorConcepts } from "../_components/InvestorConcepts";

import { InvestorAvatar } from "../_components/Avatar";
import { INVESTOR_PHOTOS } from "../_components/photos";
import { PublicProfileSection } from "../_components/PublicProfile";
import { SyncPortfoliosButton } from "../_components/SyncPortfoliosButton";

export const dynamic = "force-dynamic";
export const revalidate = 0;

type PageProps = {
  params: Promise<{ slug: string }>;
  searchParams: Promise<{ vista?: string; pagina?: string }>;
};

export async function generateMetadata({
  params,
}: PageProps): Promise<Metadata> {
  const { slug } = await params;
  const t = await getT();
  try {
    const investor = await getInvestor(slug);
    return { title: investor ? t('investors.detail.metaTitle', { name: investor.name }) : t('investors.detail.notFound') };
  } catch {
    return { title: t('investors.hub.title') };
  }
}

export default async function InvestorPage({
  params,
  searchParams,
}: PageProps) {
  const { slug } = await params;
  const { vista, pagina } = await searchParams;
  const t = await getT();
  const view = VIEWS.some((item) => item.id === vista) ? vista : "posiciones";

  let choices: Awaited<ReturnType<typeof getInvestors>>;
  let investor: Awaited<ReturnType<typeof getInvestor>>;
  let portfolio: Awaited<ReturnType<typeof getInvestorPortfolio>> | null = null;
  let documents: Awaited<ReturnType<typeof getKnowledgeLetters>> = [];
  let lettersUnavailable = false;
  try {
    // Cartera en paralelo con ficha y selector: en serie, cada lectura
    // en frío apilaba su espera sobre la anterior y la ficha tardaba la
    // suma de las tres. Un slug inexistente da 404 en cartera igual que
    // en ficha: se degrada a null y manda el notFound() de la ficha.
    const portfolioPromise =
      view !== "cartas"
        ? getInvestorPortfolio(slug).catch((error: unknown) => {
            if (
              error instanceof AppError &&
              error.code === "RESEARCH_API_ERROR" &&
              error.statusCode === 404
            ) {
              return null;
            }
            throw error;
          })
        : Promise.resolve(null);
    [investor, choices, portfolio] = await Promise.all([
      getInvestor(slug),
      getInvestors(),
      portfolioPromise,
    ]);
    if (!investor) notFound();
    if (view === "cartas") {
      try {
        documents = await getKnowledgeLetters();
      } catch (error) {
        if (!isBackendUnavailableError(error)) throw error;
        lettersUnavailable = true;
      }
    }
  } catch (error) {
    if (isBackendUnavailableError(error)) {
      return (
        <BackendOffline
          feature={t('investors.hub.title')}
          retryHref={`/inversores/${slug}`}
        />
      );
    }
    throw error;
  }

  const photo = INVESTOR_PHOTOS[investor.slug];

  return (
    <main
      id="content"
      tabIndex={-1}
      className="mx-auto flex w-full min-w-0 max-w-4xl flex-col gap-5 overflow-x-clip"
    >
      <InvestorSelector investors={choices.investors} selected={investor.slug} />

      <header className="flex items-center gap-3">
        <InvestorAvatar name={investor.name} priority size="lg" slug={investor.slug} />
        <div className="min-w-0">
          <h1 className="truncate text-xl font-semibold sm:text-2xl text-gray-100">
            {investor.name}
          </h1>
          <p className="text-base text-gray-500">{investor.firm}</p>
          {photo ? (
            <p className="mt-1 text-xs text-gray-500">
              {t('investors.detail.photo')} {photo.author},{" "}
              <a
                className="hover:underline"
                href={photo.licenseUrl}
                rel="noreferrer"
                target="_blank"
              >
                {photo.license}
              </a>
              , {t('investors.detail.via')}{" "}
              <a
                className="hover:underline"
                href={photo.source}
                rel="noreferrer"
                target="_blank"
              >
                Wikimedia Commons
              </a>
            </p>
          ) : null}
        </div>
      </header>

      <InvestorViewSelector slug={investor.slug} view={view ?? "posiciones"} />
      {view !== "cartas" && portfolio ? <>
      {investor.has_13f && portfolio.positions.length === 0 ? (
        <div className="flex flex-col items-center gap-4 rounded-2xl border border-gray-800 bg-surface-1 p-8 text-center">
          <p className="text-gray-300">{t('investors.hub.noneSynced')}</p>
          <SyncPortfoliosButton />
        </div>
      ) : (
        <Portfolio
          portfolio={portfolio}
          view={view ?? "posiciones"}
          pagina={pagina}
        />
      )}
      {!investor.has_13f && investor.public_profile ? (
        <PublicProfileSection profile={investor.public_profile} />
      ) : null}
      </> : null}
      {view === "cartas" ? <InvestorLetters
        slug={investor.slug}
        documents={documents}
        unavailable={lettersUnavailable}
        pagina={pagina}
        publicLetters={investor.public_profile?.letters}
      /> : null}

      <InvestorConcepts slug={investor.slug} />
    </main>
  );
}
