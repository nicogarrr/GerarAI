import type { TranslationKey } from '@/lib/i18n/t';

/** Remote codes may equal inherited object names. Only map explicit entries. */
export function lookupResearchLabel(labels: Readonly<Record<string, TranslationKey>>, code: string): TranslationKey | undefined {
    return Object.hasOwn(labels, code) ? labels[code] : undefined;
}
