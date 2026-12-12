/**
 * Recorrido de opciones en la ficha del concepto «opciones».
 * Antes era un gráfico estático (strike 100, prima 5); ahora ese mismo
 * ejemplo es el punto de partida del laboratorio interactivo OptionsLab.
 * Ejemplo didáctico con cifras hipotéticas, nunca cotizaciones reales.
 */
import { getT } from "@/lib/i18n/server";
import { OptionsLab } from "./OptionsLab";

export async function OptionPayoff() {
  const t = await getT();
  return (
    <section
      aria-label={t('investors.payoff.aria')}
      className="flex flex-col gap-4 rounded-2xl border border-gray-800 bg-surface-1 p-5"
    >
      <h2 className="text-lg font-medium text-gray-100">
        {t('investors.payoff.title')}
      </h2>
      <p className="text-sm text-gray-400">
        {t('investors.payoff.terms')}
      </p>
      <OptionsLab />
    </section>
  );
}
