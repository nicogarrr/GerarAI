'use client';

import { useEffect, useRef, useState } from 'react';
import { useT } from '@/lib/i18n/client';

/** Una única escritura por panel. Un corte de red no prueba que el servidor
 * no la ejecutara: liberamos los controles sin reintentar automáticamente. */
export function useThesisMutation() {
  const t = useT();
  // Al salir de la edición se puede completar la petición ya iniciada,
  // pero no arrancar una segunda escritura desde un panel desmontado.
  const active = useRef(true);
  useEffect(() => {
    active.current = true;
    return () => { active.current = false; };
  }, []);
  const isCurrent = () => active.current;
  const inFlight = useRef(false);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function run(task: () => Promise<void>) {
    if (inFlight.current) return;
    inFlight.current = true;
    setPending(true);
    setError(null);
    try {
      await task();
    } catch {
      setError(t('ui.rootError.unexpected'));
    } finally {
      inFlight.current = false;
      setPending(false);
    }
  }

  return { pending, error, setError, run, isCurrent };
}
