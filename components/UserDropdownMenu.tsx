'use client';

// Menú de usuario completo (radix DropdownMenu + contenido), cargado con
// next/dynamic desde UserDropdown: radix-menu + floating-ui (~30-40 KB min)
// solo se descargan cuando el menú va a abrirse (preload en hover/focus del
// trigger), no en la primera carga del shell autenticado.
import { useEffect, useState } from "react";
import {
    DropdownMenu,
    DropdownMenuContent,
    DropdownMenuItem,
    DropdownMenuLabel,
    DropdownMenuSeparator,
    DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { Avatar, AvatarFallback } from "@/components/ui/avatar"
import { useRouter } from "next/navigation";
import { Button } from "@/components/ui/button";
import { BrainCircuit, ChevronDown, CircleHelp, Download, Eye, EyeOff, FlaskConical, LogOut, Settings, ShieldCheck } from "lucide-react";
import { signOut } from "@/lib/actions/auth.actions";
import { lazyToast } from "@/lib/lazy-toast";
import { runSignOut } from "@/lib/auth/sign-out-flow";
import { clearPrivateViewsOnSignOut } from "@/lib/auth/private-view-cache";
import { useT } from "@/lib/i18n/client";
import { applyPrivacyMode, initPrivacyMode } from "@/lib/privacy-mode";

const UserDropdownMenu = ({ user, initiallyOpen = false }: { user: User; initiallyOpen?: boolean }) => {
    const router = useRouter();
    const t = useT();
    const [open, setOpen] = useState(initiallyOpen);
    const [privacyMode, setPrivacyMode] = useState(false);
    useEffect(() => { setPrivacyMode(initPrivacyMode()); }, []);
    const handleSignOut = async () => {
        await runSignOut({
            signOut,
            clearPrivateViews: clearPrivateViewsOnSignOut,
            push: (path) => router.push(path),
            refresh: () => router.refresh(),
            notifyError: (title, description) => lazyToast.error(title, { description }),
        });
    }

    return (
        <DropdownMenu open={open} onOpenChange={setOpen}>
            <DropdownMenuTrigger asChild>
                {/* Sin aria-label: el nombre accesible sale del texto (WCAG 2.5.3,
                    label-in-name). El nombre visible va aria-hidden y la etiqueta
                    completa se interpola en UN solo span sr-only: con dos spans
                    hermanos Chromium metia un espacio al calcular el nombre y
                    quedaba "…borrable , menú de usuario" (espacio antes de la
                    coma). En móvil el nombre se oculta a la vista pero no al
                    lector… salvo que ahora el lector usa el span interpolado. */}
                <Button className="flex h-9 max-sm:min-h-11 max-sm:w-11 max-sm:has-[>svg]:px-0 items-center gap-2 rounded-lg border border-transparent bg-transparent px-2 text-gray-300 shadow-none hover:border-gray-700/70 hover:bg-surface-2/80">
                    <Avatar aria-hidden="true" className="h-7 w-7 ring-1 ring-teal-400/30">
                        <AvatarFallback className="bg-teal-500 text-gray-900 text-xs font-bold">
                            {user.name[0]}
                        </AvatarFallback>
                    </Avatar>
                    {/* max-w + truncate: un nombre largo (p. ej. cuentas de
                        prueba) se comía el hueco del buscador a 768-1024px y
                        rompía su caja; el nombre completo sigue en el menú. */}
                    {/* md:whitespace-nowrap + md:overflow-hidden: not-sr-only
                        resetea white-space y overflow a normal/visible y se
                        cargaba el truncate (el nombre envolvía a 3 líneas). */}
                    <span aria-hidden="true" className="sr-only max-w-36 truncate text-sm font-medium text-gray-300 md:not-sr-only md:inline md:overflow-hidden md:whitespace-nowrap lg:max-w-60">{user.name}</span>
                    <span className="sr-only">{t('shell.user.menuLabel', { name: user.name })}</span>
                    <ChevronDown aria-hidden="true" className="hidden h-4 w-4 text-gray-500 md:inline" />
                </Button>
            </DropdownMenuTrigger>
            {/* `align="end" + sideOffset` sustituye al `relative right-5` con el
                que se corregia a mano la alineacion del menu. El tope de ancho
                evita que un nombre o email largo desborde la pantalla en
                movil (390px): el texto se trunca, el menu no empuja el layout. */}
            <DropdownMenuContent align="end" sideOffset={8} className="surface-elevated max-w-[calc(100vw-1rem)] border-gray-700/70 bg-surface-1/95 text-gray-300 backdrop-blur-xl">
                <DropdownMenuLabel>
                    <div className="flex items-center gap-3 py-2">
                        <Avatar className="h-10 w-10 shrink-0">
                            <AvatarFallback className="bg-teal-500 text-gray-900 text-sm font-bold">
                                {user.name[0]}
                            </AvatarFallback>
                        </Avatar>
                        <div className="flex min-w-0 flex-col">
                            <span className='truncate text-base font-medium text-gray-400'>
                                {user.name}
                            </span>
                            <span className="truncate text-sm text-gray-500">{user.email}</span>
                        </div>
                    </div>
                </DropdownMenuLabel>
                <DropdownMenuSeparator className="bg-gray-700/50" />
                <DropdownMenuItem
                    onClick={() => router.push("/help")}
                    className="cursor-pointer max-sm:min-h-11 text-sm font-medium text-gray-100 transition-colors focus:text-teal-300"
                >
                    <CircleHelp aria-hidden="true" className="mr-2 hidden h-4 w-4 sm:block" />
                    {t('nav.items.ayuda')}
                </DropdownMenuItem>
                <DropdownMenuSeparator className="bg-gray-700/50" />
                <DropdownMenuItem
                    onClick={() => router.push("/settings/ia")}
                    className="cursor-pointer max-sm:min-h-11 text-sm font-medium text-gray-100 transition-colors focus:text-teal-300"
                >
                    <BrainCircuit aria-hidden="true" className="mr-2 hidden h-4 w-4 sm:block" />
                    {t('shell.user.aiModel')}
                </DropdownMenuItem>
                <DropdownMenuItem
                    onClick={() => router.push("/export")}
                    className="cursor-pointer max-sm:min-h-11 text-sm font-medium text-gray-100 transition-colors focus:text-teal-300"
                >
                    <Download aria-hidden="true" className="mr-2 hidden h-4 w-4 sm:block" />
                    {t('nav.items.export')}
                </DropdownMenuItem>
                <DropdownMenuSeparator className="bg-gray-700/50" />
                <DropdownMenuItem
                    onClick={() => router.push("/paper-trading")}
                    className="cursor-pointer max-sm:min-h-11 text-sm font-medium text-gray-100 transition-colors focus:text-teal-300"
                >
                    <FlaskConical aria-hidden="true" className="mr-2 hidden h-4 w-4 sm:block" />
                    {t('nav.items.cuentaDemo')}
                </DropdownMenuItem>
                <DropdownMenuSeparator className="bg-gray-700/50" />
                <DropdownMenuItem
                    onClick={() => router.push("/settings")}
                    className="cursor-pointer max-sm:min-h-11 text-sm font-medium text-gray-100 transition-colors focus:text-teal-300"
                >
                    <Settings aria-hidden="true" className="mr-2 hidden h-4 w-4 sm:block" />
                    {t('shell.user.settings')}
                </DropdownMenuItem>
                <DropdownMenuItem
                    onClick={() => router.push("/security")}
                    className="cursor-pointer max-sm:min-h-11 text-sm font-medium text-gray-100 transition-colors focus:text-teal-300"
                >
                    <ShieldCheck aria-hidden="true" className="mr-2 hidden h-4 w-4 sm:block" />
                    {t('shell.user.security')}
                </DropdownMenuItem>
                <DropdownMenuItem
                    onSelect={(event) => event.preventDefault()}
                    onClick={() => {
                        const next = !privacyMode;
                        setPrivacyMode(next);
                        applyPrivacyMode(next);
                    }}
                    aria-pressed={privacyMode}
                    className="cursor-pointer max-sm:min-h-11 text-sm font-medium text-gray-100 transition-colors focus:text-teal-300"
                >
                    {privacyMode
                        ? <EyeOff aria-hidden="true" className="mr-2 hidden h-4 w-4 sm:block" />
                        : <Eye aria-hidden="true" className="mr-2 hidden h-4 w-4 sm:block" />}
                    {t('shell.user.privacyMode')}
                </DropdownMenuItem>
                <DropdownMenuItem
                    onClick={handleSignOut}
                    className="cursor-pointer max-sm:min-h-11 text-sm font-medium text-gray-100 transition-colors focus:text-teal-300"
                >
                    <LogOut aria-hidden="true" className="mr-2 hidden h-4 w-4 sm:block" />
                    {t('shell.user.signOut')}
                </DropdownMenuItem>
            </DropdownMenuContent>
        </DropdownMenu>
    )
}
export default UserDropdownMenu
