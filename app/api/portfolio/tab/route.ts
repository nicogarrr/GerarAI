import { NextResponse } from 'next/server';
import { withAuthErrors } from '@/lib/auth/route-auth';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { getLocale, getT } from '@/lib/i18n/server';
import { backendMessage } from '@/lib/research/backend-error-es';
import { parseHistoryKind, HISTORY_PAGE_SIZE } from '@/components/portfolio/portfolio-history';
import { getPortfolioHistory } from '@/lib/actions/portfolio-history.actions';
import {
  getPortfolioDividendProjection,
  getPortfolioForecast,
  getPortfolioMoves,
  getPortfolioScores,
  getPortfolioTearsheetStrict,
  getPortfolioWealth,
} from '@/lib/actions/portfolio.actions';
import { isAllowedPortfolioTabParam, normalizePortfolioTab } from '@/lib/portfolio/tab';

async function getHandler(request: Request) {
  const user = await requireAuthenticatedUser();
  const url = new URL(request.url);
  const rawTab = url.searchParams.get('tab');
  if (!isAllowedPortfolioTabParam(rawTab)) {
    return NextResponse.json({ error: 'Invalid portfolio tab' }, { status: 400 });
  }
  const tab = normalizePortfolioTab(rawTab);
  const ti = await getT();
  const locale = await getLocale();

  const streams: Record<string, { value: unknown; error: string | null }> = {};

  switch (tab) {
    case 'posiciones':
      break;
    case 'resumen': {
      const [scores, tearsheet] = await Promise.all([
        getPortfolioScores(user.id)
          .then((value) => ({ value, error: null as string | null }))
          .catch((error) => ({
            value: { quality: null, growth: null, value: null, dividend: null, cagr3y: null },
            error: error instanceof Error ? backendMessage(error.message, locale) : ti('portfolio.page.loadScoresFailed'),
          })),
        getPortfolioTearsheetStrict(user.id)
          .then((value) => ({ value, error: null as string | null }))
          .catch((error) => ({
            value: null,
            error: error instanceof Error ? backendMessage(error.message, locale) : ti('portfolio.page.loadTearsheetFailed'),
          })),
      ]);
      streams.scores = scores;
      streams.tearsheet = tearsheet;
      break;
    }
    case 'factores': {
      streams.scores = await getPortfolioScores(user.id)
        .then((value) => ({ value, error: null as string | null }))
        .catch((error) => ({
          value: { quality: null, growth: null, value: null, dividend: null, cagr3y: null },
          error: error instanceof Error ? backendMessage(error.message, locale) : ti('portfolio.page.loadScoresFailed'),
        }));
      break;
    }
    case 'historial': {
      streams.tearsheet = await getPortfolioTearsheetStrict(user.id)
        .then((value) => ({ value, error: null as string | null }))
        .catch((error) => ({
          value: null,
          error: error instanceof Error ? backendMessage(error.message, locale) : ti('portfolio.page.loadTearsheetFailed'),
        }));
      break;
    }
    case 'movimientos': {
      const historyKind = parseHistoryKind({
        kind: url.searchParams.get('kind') ?? undefined,
        type: url.searchParams.get('type') ?? undefined,
      });
      const rawOffset = url.searchParams.get('historyOffset') ?? url.searchParams.get('transactionOffset');
      const offset = Number.isSafeInteger(Number(rawOffset)) && Number(rawOffset) >= 0 ? Number(rawOffset) : 0;
      const [history, moves] = await Promise.all([
        getPortfolioHistory(user.id, historyKind, offset, HISTORY_PAGE_SIZE)
          .then((value) => ({ value, error: null as string | null }))
          .catch((error) => ({
            value: { items: [], total: 0, hasMore: false, nextOffset: null, kind: historyKind, offset, limit: HISTORY_PAGE_SIZE },
            error: error instanceof Error ? backendMessage(error.message, locale) : ti('portfolio.page.loadTransactionsFailed'),
          })),
        getPortfolioMoves()
          .then((value) => ({ value, error: null as string | null }))
          .catch(() => ({ value: null, error: ti('portfolio.page.loadMovesFailed') })),
      ]);
      streams.history = history;
      streams.moves = moves;
      break;
    }
    case 'prevision': {
      streams.forecast = await getPortfolioForecast()
        .then((value) => ({ value, error: null as string | null }))
        .catch((error) => ({
          value: null,
          error: error instanceof Error ? backendMessage(error.message, locale) : ti('portfolio.page.loadForecastFailed'),
        }));
      break;
    }
    case 'dividendos': {
      streams.dividends = await getPortfolioDividendProjection()
        .then((value) => ({ value, error: null as string | null }))
        .catch((error) => ({
          value: null,
          error: error instanceof Error ? backendMessage(error.message, locale) : ti('portfolio.page.loadDividendsFailed'),
        }));
      break;
    }
    case 'patrimonio': {
      streams.wealth = await getPortfolioWealth()
        .then((value) => ({ value, error: null as string | null }))
        .catch((error) => ({
          value: null,
          error: error instanceof Error ? backendMessage(error.message, locale) : ti('portfolio.wealth.loadError'),
        }));
      break;
    }
  }

  return NextResponse.json({ tab, streams }, { headers: { 'Cache-Control': 'no-store' } });
}

export const GET = withAuthErrors(getHandler);
