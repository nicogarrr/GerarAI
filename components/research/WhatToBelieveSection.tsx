import { getWhatToBelieve } from '@/lib/research/what-to-believe';
import { getCanonicalFairValue } from '@/lib/research/fair-value';
import { getLocale } from '@/lib/i18n/server';
import { FairValueCard } from './FairValueCard';
import { WhatToBelieveView } from './WhatToBelieveView';

export async function WhatToBelieveSection({ ticker }: { ticker: string }) {
    const [data, fairValue, locale] = await Promise.all([
        getWhatToBelieve(ticker),
        getCanonicalFairValue(ticker),
        getLocale(),
    ]);
    return (
        <div className="space-y-4">
            {/* Misma lectura canónica que el Resumen: una sola cifra de valor
                justo; «qué hace falta creer» y los escenarios no la sustituyen. */}
            <FairValueCard locale={locale} reading={fairValue} ticker={ticker} />
            <WhatToBelieveView data={data} />
        </div>
    );
}
