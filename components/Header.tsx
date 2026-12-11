import Link from 'next/link';
import HeaderAlertsLink from '@/components/layout/HeaderAlertsLink';
import { GerarAIWordmark } from '@/components/GerarAIWordmark';
import UserDropdown from '@/components/UserDropdown';
import SearchCommand from '@/components/SearchCommand';
import MobileNav from '@/components/MobileNav';
import HeaderBrainButton from '@/components/brain/HeaderBrainButton';
import { getT } from '@/lib/i18n/server';

/**
 * Cabecera de una sola fila en TODOS los viewports. Antes el buscador ocupaba
 * una segunda fila a full-width por debajo de sm, dejando ~112px de chrome
 * sticky permanente en movil; ahora por debajo de sm solo hay un icono de lupa
 * que abre el mismo dialogo (Ctrl+K y "/" tambien lo abren).
 */
const Header = async ({ user, initialStocks }: { user: User; initialStocks?: StockWithWatchlistStatus[] }) => {
    const t = await getT();
    return (
        <header className="header">
            {/* El padding horizontal vive unicamente en `.container`; antes se
                sumaba tres veces (container + header-wrapper + px-4 sm:px-6). */}
            <div className="container header-wrapper">
                <div className="flex min-w-0 shrink-0 items-center gap-1">
                    <MobileNav initialStocks={initialStocks} />
                    <Link href="/inicio" prefetch={false} aria-label={t('shell.header.homeAria')} className="flex min-h-11 items-center justify-center gap-2">
                        <span className="min-[360px]:hidden"><GerarAIWordmark compact /></span>
                        <span className="hidden min-[360px]:inline-flex"><GerarAIWordmark /></span>
                    </Link>
                </div>

                <div className="mx-auto hidden min-w-0 flex-1 sm:flex sm:max-w-xl">
                    <SearchCommand renderAs="button" initialStocks={initialStocks} />
                </div>

                <div className="ml-auto flex shrink-0 items-center gap-1">
                    <div className="sm:hidden">
                        <HeaderBrainButton />
                    </div>
                    <div className="sm:hidden">
                        <SearchCommand
                            renderAs="icon"
                            initialStocks={initialStocks}
                        />
                    </div>
                    <HeaderAlertsLink label={t('shell.header.alerts')} />
                    <UserDropdown user={user} />
                </div>
            </div>
        </header>
    )
}
export default Header
