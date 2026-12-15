import { isBrokenCompanyName } from '@/lib/research/company-name';

/**
 * Nombre destacable de un mover de mercado en nivel Simple: quien empieza
 * reconoce «NVIDIA», no «NVDA». Devuelve el nombre a destacar o null si no
 * es publicable (ausente, no-string de una copia antigua, placeholder igual
 * al ticker o nombre roto del master, con la guarda compartida
 * isBrokenCompanyName). Nunca se inventa: solo se usa el nombre que ya
 * trae el dato.
 */
export function moverDisplayName(name: unknown, ticker: string): string | null {
    if (typeof name !== 'string') return null;
    const clean = name.trim();
    if (!clean) return null;
    if (clean.toUpperCase() === ticker.trim().toUpperCase()) return null;
    if (isBrokenCompanyName(clean)) return null;
    return clean;
}
