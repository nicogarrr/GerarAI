/** Turnos previos que viajan con la pregunta del Cerebro: acotados, solo texto. */
export type BrainHistoryTurn = { role: 'user' | 'assistant'; content: string };

type PanelTurn = BrainHistoryTurn & { needsReply?: boolean; failed?: boolean };

/** Una pregunta en curso y su posible aviso se ven en el panel pero no
 * son contexto para el siguiente envío ni una respuesta que guardar. */
export function isHistoryTurn(turn: PanelTurn, index: number, turns: PanelTurn[]): boolean {
    if (turn.failed) return false;
    if (!turn.needsReply) return true;
    const reply = turns[index + 1];
    return reply?.role === 'assistant' && !reply.failed;
}

export function trimBrainHistory(history?: BrainHistoryTurn[] | null): BrainHistoryTurn[] {
    return (history ?? [])
        .filter((turn) => (turn.role === 'user' || turn.role === 'assistant') && turn.content.trim())
        .slice(-6)
        .map((turn) => ({ role: turn.role, content: turn.content.slice(0, 1500) }));
}
