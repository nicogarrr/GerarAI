/**
 * Esqueleto del ranking de recomendaciones mientras el motor responde: el
 * motor tarda ~10 s en arrancar en frío y sin esto la navegación se percibe
 * como «pantalla congelada» (auditoría 4, cambio 10).
 */
export default function RecomendacionesLoading() {
  return (
    <main className="mx-auto w-full max-w-3xl px-4 py-6" aria-busy="true">
      <div className="h-7 w-48 animate-pulse rounded bg-gray-800" />
      <div className="mt-2 h-4 w-full max-w-xl animate-pulse rounded bg-gray-800" />
      <div className="mt-2 h-4 w-72 animate-pulse rounded bg-gray-800" />
      <div className="mt-4 space-y-3">
        {[0, 1, 2].map((i) => (
          <div key={i} className="rounded-lg border border-gray-800 bg-gray-900/60 p-4">
            <div className="h-5 w-24 animate-pulse rounded bg-gray-800" />
            <div className="mt-2 h-4 w-full animate-pulse rounded bg-gray-800" />
            <div className="mt-2 h-4 w-3/4 animate-pulse rounded bg-gray-800" />
            <div className="mt-3 h-2 w-full animate-pulse rounded-full bg-gray-800" />
          </div>
        ))}
      </div>
    </main>
  );
}
