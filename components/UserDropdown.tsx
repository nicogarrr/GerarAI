'use client';

import { useState } from "react";
import dynamic from "next/dynamic";
import { Avatar, AvatarFallback } from "@/components/ui/avatar"
import { Button } from "@/components/ui/button";
import { ChevronDown } from "lucide-react";
import { useT } from "@/lib/i18n/client";

// El menú de usuario completo (radix-menu + floating-ui, ~30-40 KB min) se
// carga a demanda: no forma parte del JS de primera carga del shell
// autenticado. Hasta la primera interacción el trigger es un botón plano con
// el mismo marcado y atributos; el chunk se precarga en hover/focus para que
// el primer open no tenga retardo perceptible.
const preloadMenu = () => import("@/components/UserDropdownMenu");
const UserDropdownMenu = dynamic(preloadMenu);

const UserDropdown = ({ user }: { user: User }) => {
    const t = useT();
    const [armed, setArmed] = useState(false);
    if (armed) {
        return <UserDropdownMenu user={user} initiallyOpen />;
    }
    return (
        /* Mismo marcado que el trigger del menú cargado (ver
           UserDropdownMenu). aria-haspopup/aria-expanded/data-state replican
           los que radix pone en su DropdownMenuTrigger cerrado. */
        <Button
            aria-haspopup="menu"
            aria-expanded={false}
            data-state="closed"
            className="flex h-9 max-sm:min-h-11 max-sm:w-11 max-sm:has-[>svg]:px-0 items-center gap-2 rounded-lg border border-transparent bg-transparent px-2 text-chrome-ink shadow-none hover:border-theme-separator/70 hover:bg-surface-2/80"
            onPointerEnter={() => { void preloadMenu(); }}
            onFocus={() => { void preloadMenu(); }}
            onClick={() => setArmed(true)}
            onKeyDown={(event) => {
                // Enter/Espacio disparan click en navegador; ArrowDown/ArrowUp
                // abren el menú según el patrón ARIA de menu button.
                if (event.key === 'Enter' || event.key === ' ' || event.key === 'ArrowDown' || event.key === 'ArrowUp') setArmed(true);
            }}
        >
            <Avatar aria-hidden="true" className="h-7 w-7 ring-1 ring-nav-active/30">
                <AvatarFallback className="bg-chrome-avatar text-chrome-avatar-ink text-xs font-bold">
                    {user.name[0]}
                </AvatarFallback>
            </Avatar>
            {/* max-w + truncate: un nombre largo (p. ej. cuentas de
                prueba) se comía el hueco del buscador a 768-1024px y
                rompía su caja; el nombre completo sigue en el menú. */}
            {/* md:whitespace-nowrap + md:overflow-hidden: not-sr-only
                resetea white-space y overflow a normal/visible y se
                cargaba el truncate (el nombre envolvía a 3 líneas). */}
            <span aria-hidden="true" className="sr-only max-w-36 truncate text-sm font-medium text-chrome-ink md:not-sr-only md:inline md:overflow-hidden md:whitespace-nowrap lg:max-w-60">{user.name}</span>
            <span className="sr-only">{t('shell.user.menuLabel', { name: user.name })}</span>
            <ChevronDown aria-hidden="true" className="hidden h-4 w-4 text-muted-foreground md:inline" />
        </Button>
    )
}
export default UserDropdown
