/**
 * Reserva del Suspense de la cotización de cabecera (#grafico). Reproduce la
 * estructura final de CompanyHeaderQuote (cotización + tira de métricas +
 * hueco del gráfico) con alturas equivalentes: con el fallback anterior
 * (h-40) la llegada del streaming desplazaba la página ~487px en móvil
 * (~76px en desktop) bajo los ojos del usuario. Las alturas son una
 * aproximación deliberada, no una réplica exacta: mantener sincronizadas con
 * CompanyHeaderQuote y con el placeholder de CompanyTechnicalWorkspace
 * (h-[40rem] sm:h-[44rem] xl:h-[49rem]: lienzo + cabecera + conmutador
 * + lectura + rangos; la reserva anterior de 400px dejaba >200px de
 * salto al llegar el gráfico real).
 *
 * `compact` replica la variante compacta de CompanyHeaderQuote (vistas
 * secundarias de la ficha: solo etiqueta, precio e insignia, ~93px en
 * móvil). Sin él la reserva completa (~690px con tira de métricas y gráfico
 * que la variante compacta nunca pinta) colapsaba al llegar el streaming y
 * movía la página ~600px (CLS medido en prod 0.22-0.26 a 390x844, primera
 * visita fría a ?view=tesis/finanzas).
 */
export function CompanyHeaderQuoteSkeleton({ compact = false, withDecision = false, label }: { compact?: boolean; withDecision?: boolean; label?: string }) {
    return (
        <div className="flex w-full flex-col gap-4" data-testid="company-header-quote-skeleton">
            {label ? <p className="text-sm text-gray-400" role="status">{label}</p> : null}
            <div aria-hidden="true" className="flex w-full animate-pulse flex-col gap-4">
            {/* Cotización: etiqueta, precio, insignia de variación y fechas. */}
            <div>
                <div className="h-3 w-24 rounded bg-gray-800" />
                <div className="mt-1 h-10 w-44 rounded bg-gray-800 sm:h-12" />
                <div className="mt-2 h-7 w-40 rounded-full bg-gray-800" />
                {compact ? null : (
                    <>
                        <div className="mt-2 h-3 w-48 rounded bg-gray-800" />
                        <div className="mt-1 h-3 w-32 rounded bg-gray-800" />
                    </>
                )}
            </div>
            {/* Decisión compacta (<xl) tras el precio: reserva aproximada de
                ThesisDecisionCard compact (título+veredicto, 3 cifras en
                fila, nota y aviso/enlace). Sin ella el streaming empujaba
                OHLC y gráfico ~220px. En xl la tarjeta no se pinta. */}
            {!compact && withDecision ? (
                <div className="h-[220px] space-y-3 rounded-xl border border-gray-800 bg-surface-1 p-4 xl:hidden">
                    <div className="h-4 w-40 rounded bg-gray-800" />
                    <div className="h-8 w-56 max-w-full rounded bg-gray-800" />
                    <div className="grid grid-cols-3 gap-3">{[0, 1, 2].map((i) => <div className="h-12 rounded-lg bg-gray-800" key={i} />)}</div>
                    <div className="h-3 w-3/4 rounded bg-gray-800" />
                    <div className="h-3 w-1/2 rounded bg-gray-800" />
                </div>
            ) : null}
            {compact ? null : (
                <>
                    {/* Tira de métricas: 2 columnas en móvil, 4 en sm+. */}
                    <div className="min-w-0 max-w-full">
                        <div className="grid min-w-0 grid-cols-2 gap-x-3 border-y border-gray-800 sm:grid-cols-4 sm:gap-x-0 sm:divide-x sm:divide-gray-800">
                            {['Apertura', 'Máximo', 'Mínimo', 'Cierre anterior'].map((label) => (
                                <div className="min-w-0 py-3 sm:px-3 sm:first:pl-0" key={label}>
                                    <div className="h-3 w-14 rounded bg-gray-800" />
                                    <div className="mt-1 h-4 w-20 rounded bg-gray-800" />
                                </div>
                            ))}
                        </div>
                        <div className="mt-2 h-3 w-64 max-w-full rounded bg-gray-800" />
                    </div>
                    {/* Gráfico: misma reserva que el placeholder del dynamic import. */}
                    <div className="flex h-[40rem] flex-col justify-end gap-3 rounded-xl border border-gray-800 bg-surface-1 p-4 sm:h-[44rem] xl:h-[49rem]">
                        <div className="h-3 w-32 rounded bg-gray-800" />
                        <div className="flex h-56 items-end gap-2">{[35, 55, 45, 70, 60, 85, 75, 95].map((h, i) => <div className="flex-1 rounded-t bg-gray-800" key={i} style={{ height: `${h}%` }} />)}</div>
                        <div className="h-3 w-full rounded bg-gray-800" />
                    </div>
                </>
            )}
            </div>
        </div>
    );
}
