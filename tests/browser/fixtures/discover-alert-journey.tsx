import { createRoot } from 'react-dom/client';
import { useState } from 'react';
import DiscoverIdeasBlock from '@/components/discover/DiscoverIdeasBlock';
import FollowButton from '@/components/screener/FollowButton';
import QuickAlertButton from '@/components/research/QuickAlertButton';
import AlertsManager from '@/components/alerts/AlertsManager';
import { buildCrumbs } from '@/lib/nav/build-crumbs';
import { useT } from '@/lib/i18n/client';
import '../../../app/globals.css';

const root = createRoot(document.getElementById('root')!);
const ticker = 'LOCAL';
const url = location.pathname;
const followed = sessionStorage.getItem('followed') === '1';

function Surface({ ideas }: { ideas: React.ReactNode }) {
    const t = useT();
    const [path] = useState(url);
    return <main className="mx-auto max-w-4xl p-4 sm:p-8">
        <nav aria-label="Navegación de prueba" className="flex flex-wrap gap-4 pb-5 text-sm">
            <a href="/discover">Descubrir</a><a href="/watchlist">Watchlist</a><a href="/calendar">Calendario</a><a href="/macro-calendar">Calendario macro</a>
        </nav>
        {path === '/discover' ? <><h1 className="mb-4 text-2xl">Descubrir</h1>{ideas}</> : path === `/research/${ticker}` ? <>
            <h1 className="mb-4 text-2xl">Empresa sintética · {ticker}</h1>
            <FollowButton symbol={ticker} isFollowed={followed} compact />
        </> : path === '/watchlist' ? <>
            <h1 className="mb-4 text-2xl">Watchlist</h1>
            {followed && <article className="surface-card rounded-lg bg-surface-1 p-3"><a href={`/research/${ticker}`}>{ticker}</a><QuickAlertButton ticker={ticker} iconOnly /></article>}
        </> : path === '/alerts' ? <><h1 className="mb-4 text-2xl">Alertas</h1><AlertsManager /></> : <>
            <p data-testid="crumbs">{buildCrumbs(path).map(item => item.labelKey ? t(item.labelKey) : item.rawLabel).join(' › ')}</p>
            <h1 className="mb-4 mt-4 text-2xl">{t(path === '/calendar' ? 'calendar.catalysts.headerTitle' : 'calendar.macro.headerTitle')}</h1>
        </>}
    </main>;
}

void (async () => root.render(<Surface ideas={url === '/discover' ? await DiscoverIdeasBlock() : null} />))();
