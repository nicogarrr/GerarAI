'use client';

import { useEffect } from 'react';

import { reportClientError } from '@/lib/report-client-error';

/** Engancha los errores no capturados del navegador al informe de errores. No pinta nada. */
export default function ClientErrorListeners() {
  useEffect(() => {
    const onError = (event: ErrorEvent) => {
      reportClientError(event.error ?? event.message, 'onerror');
    };
    const onRejection = (event: PromiseRejectionEvent) => {
      reportClientError(event.reason, 'unhandledrejection');
    };
    window.addEventListener('error', onError);
    window.addEventListener('unhandledrejection', onRejection);
    return () => {
      window.removeEventListener('error', onError);
      window.removeEventListener('unhandledrejection', onRejection);
    };
  }, []);
  return null;
}
