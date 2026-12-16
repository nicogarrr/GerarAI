/** Recarga también los layouts que una navegación del App Router reutiliza. */
export function hardNavigate(href: string): void {
    const { pathname, search, hash } = window.location;
    if (href === `${pathname}${search}${hash}`) {
        // Con un fragmento, navegar a la misma URL puede ser solo un salto
        // dentro del documento. El cambio de cookie exige una nueva petición.
        window.location.reload();
    } else {
        window.location.replace(href);
    }
}
