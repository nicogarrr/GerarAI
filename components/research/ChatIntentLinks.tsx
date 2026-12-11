'use client';

import { useId } from 'react';
import { Button } from '@/components/ui/button';
import { openBrain } from '@/lib/brain/open-brain';
import { markEarlyOpenHydrated } from '@/lib/early-open';
import { useT } from '@/lib/i18n/client';
import { CHAT_INTENTS } from '@/lib/research/chat-intents';

/**
 * Atajos por intención (WorldStocks punto 4). Formulan la pregunta y la
 * ENVIAN al Cerebro con el ticker puesto, como las sugerencias del panel:
 * no añaden respuestas nuevas ni texto generado, y el usuario no tiene que
 * pulsar «Enviar pregunta» después (antes solo se rellenaba la caja y, con
 * la pausa resuelta, el botón quedaba deshabilitado y no se enviaba nada).
 */
export function ChatIntentLinks({ ticker }: { ticker: string }) {
  const t = useT();
  const sendHintId = useId();
  return (
    <div className="mb-3 space-y-2">
      <p id={sendHintId} className="text-xs text-gray-400">{t('research.chatIntents.sendHint')}</p>
      <div className="flex flex-wrap gap-2">
        {CHAT_INTENTS.map((intent) => {
          const detail = { ticker, question: intent.question(ticker), send: true as const };
          return (
            <Button key={intent.key} type="button" variant="outline" aria-describedby={sendHintId} ref={markEarlyOpenHydrated} data-early-open="brain" data-early-open-detail={JSON.stringify(detail)} onClick={() => openBrain(detail)}>
              {intent.label}
            </Button>
          );
        })}
      </div>
    </div>
  );
}
