import type { DcaAlertSettings } from '@/lib/actions/dca-settings.actions';
import type { TranslateFn } from '@/lib/i18n/translate';

/** «Valores activos: subida desde 3X; bajada hasta 1X.» La misma frase en el formulario y en el índice de Ajustes. */
export function dcaActiveValuesText(dca: DcaAlertSettings, t: TranslateFn): string {
  const up = dca.up_min_level
    ? t('settings.dca.fromLevel', { level: dca.up_min_level })
    : t('settings.dca.disabledLower');
  const down = dca.down_max_level
    ? t('settings.dca.toLevel', { level: dca.down_max_level })
    : t('settings.dca.disabledLower');
  return t('settings.dca.activeValues', { up, down });
}
