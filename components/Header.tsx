import Link from 'next/link';
import HeaderAlertsLink from '@/components/layout/HeaderAlertsLink';
import { GerarAIWordmark } from '@/components/GerarAIWordmark';
import UserDropdown from '@/components/UserDropdown';
import SearchCommand from '@/components/SearchCommand';
import MobileNav from '@/components/MobileNav';
import HeaderBrainButton from '@/components/brain/HeaderBrainButton';
import { getT } from '@/lib/i18n/server';
import type { ExperienceMode } from '@/lib/ui/experience-mode';

/**
 * Cabecera de una sola fila en TODOS los viewports. Antes el buscador ocupaba
 * una segunda fila a full-width por debajo de sm, dejando ~112px de chrome
 * sticky permanente en movil; ahora por debajo de sm solo hay un icono de lupa
 * que abre el mismo dialogo (Ctrl+K y "/" tambien lo abren).
 */
const Header = async ({ user, initialStocks, experienceMode }: { user: User; initialStocks?: StockWithWatchlistStatus[]; experienceMode?: ExperienceMode }) => {
    const t = await getT();
    return (
        <header className="header">
            {/* El padding horizontal vive unicamente en `.container`; antes se
                sumaba tres veces (container + header-wrapper + px-4 sm:px-6). */}
            <div className="container header-wrapper max-[360px]:gap-1">
                <div className="flex min-w-0 shrink-0 items-center gap-1">
                    <MobileNav />
                    {/* Con seis accesos táctiles, el logotipo completo deja la cuenta fuera de pantalla en móviles estrechos. */}
                    <Link href="/inicio" prefetch={false} aria-label={t('shell.header.homeAria')} className="flex min-h-11 min-w-11 items-center justify-center gap-2">
                        <span className="min-[448px]:hidden"><GerarAIWordmark compact /></span>
                        <span className="hidden min-[448px]:inline-flex"><GerarAIWordmark /></span>
                    </Link>
                </div>

                <div className="mx-auto hidden min-w-0 flex-1 sm:flex sm:max-w-xl">
                    <SearchCommand renderAs="button" initialStocks={initialStocks} />
                </div>

                <div className="ml-auto flex shrink-0 items-center gap-1">
                    {/* Cerebro en cabecera en todos los anchos: el flotante
                        rosa tapaba controles en casi todas las páginas. */}
                    <HeaderBrainButton />
                    <div className="sm:hidden">
                        <SearchCommand
                            renderAs="icon"
                            initialStocks={initialStocks}
                        />
                    </div>
                    {/* Nivel de detalle visible (no enterrado en Perfil):
                        dice el efectivo y lleva al selector marcado.
                        En móvil estrecho el acceso vive en Inicio y en
                        la ficha; aquí no cabe sin sacar la cuenta. */}
                    {experienceMode ? (
                        <Link href="/settings/perfil#nivel" data-testid="header-experience-level" aria-label={`${t('settings.experience.title')}: ${t(`settings.experience.options.${experienceMode}`)}`} className="hidden min-h-11 shrink-0 items-center gap-1.5 rounded-lg border border-gray-700/60 px-3 text-sm text-gray-300 transition-colors hover:border-teal-700/60 hover:text-teal-200 sm:inline-flex">
                            <span className="hidden text-gray-500 lg:inline">{t('settings.experience.title')}</span>
                            <span className="font-semibold text-teal-200">{t(`settings.experience.options.${experienceMode}`)}</span>
                        </Link>
                    ) : null}
                    <HeaderAlertsLink label={t('shell.header.alerts')} />
                    <UserDropdown user={user} />
                </div>
            </div>
        </header>
    )
}
export default Header
