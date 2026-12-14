// Compartida por layout servidor y Sidebar cliente.
export const SIDEBAR_COLLAPSED_COOKIE = 'cavaai-sidebar-collapsed';

/**
 * Atajo de pliegue del lateral: Ctrl+B / Cmd+B, el patrón de
 * satnaing/shadcn-admin (`useSidebar`). Sin Alt ni Shift: Ctrl+Shift+B y
 * Ctrl+Alt+B son de otros programas y del sistema. La comprobación de
 * «estoy escribiendo en un campo» la hace el componente, que es quien
 * conoce el target del evento.
 */
export function isSidebarToggleShortcut(event: {
    key: string;
    ctrlKey: boolean;
    metaKey: boolean;
    altKey: boolean;
    shiftKey: boolean;
}): boolean {
    return (
        (event.ctrlKey || event.metaKey) &&
        !event.altKey &&
        !event.shiftKey &&
        event.key.toLowerCase() === 'b'
    );
}
