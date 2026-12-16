'use client';
import { TickerSearchInput } from '@/components/search/TickerSearchInput';

import { useEffect, useRef, useState } from 'react';
import { Loader2 } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import {
    DialogContent,
    DialogDescription,
    DialogHeader,
    DialogTitle,
} from '@/components/ui/dialog';
import {
    Select,
    SelectContent,
    SelectItem,
    SelectTrigger,
    SelectValue,
} from '@/components/ui/select';
import {
    generateWorkProduct,
    type WorkProductRecord,
    type WorkProductType,
} from '@/lib/actions/work-products.actions';
import { showErrorToast } from '@/lib/toast';
import { classifyError, getFriendlyErrorMessage } from '@/lib/types/errors';
import { useLocale, useT } from '@/lib/i18n/client';
import type { TranslationKey } from '@/lib/i18n/t';
import dynamic from 'next/dynamic';

// El visor markdown (~47 KB gzip) solo hace falta con un documento ya
// generado en pantalla: no viaja ni siquiera en el chunk del diálogo.
function ViewerLoading() {
    const t = useT();
    return <p className="text-sm text-gray-500">{t('workProducts.loadingViewer')}</p>;
}
const ThesisMarkdown = dynamic(() => import('@/components/research/ThesisMarkdown'), {
    loading: ViewerLoading,
});
import { lazyToast as toast } from '@/lib/lazy-toast';

const PRODUCT_TYPES: Array<{ value: WorkProductType; labelKey: TranslationKey }> = [
    { value: 'one_page_memo', labelKey: 'workProducts.types.onePageMemo' },
    { value: 'full_thesis', labelKey: 'workProducts.types.fullThesis' },
    { value: 'earnings_review', labelKey: 'workProducts.types.earningsReview' },
    { value: 'valuation_memo', labelKey: 'workProducts.types.valuationMemo' },
    { value: 'capital_allocation_analysis', labelKey: 'workProducts.types.capitalAllocation' },
    { value: 'comparables', labelKey: 'workProducts.types.comparables' },
    { value: 'portfolio_review', labelKey: 'workProducts.types.portfolioReview' },
    { value: 'risk_report', labelKey: 'workProducts.types.riskReport' },
];

/**
 * Contenido del diálogo «Generar entregable»: tipo de documento, ticker
 * opcional, años y el resultado en markdown. Carga diferido al abrir el
 * diálogo (ver WorkProductButton).
 */
export default function WorkProductDialog() {
    const t = useT();
    const [productType, setProductType] = useState<WorkProductType>('one_page_memo');
    const [ticker, setTicker] = useState('');
    const [years, setYears] = useState('10');
    const [loading, setLoading] = useState(false);
    const [result, setResult] = useState<WorkProductRecord | null>(null);
    const [error, setError] = useState<string | null>(null);
    const alertRef = useRef<HTMLParagraphElement>(null);
    const locale = useLocale();
    // Reintentar desde el toast debe generar con los valores actuales, no los
    // del render que falló (el usuario pudo editar entre el fallo y Reintentar).
    const generateRef = useRef<() => Promise<void>>(async () => {});

    // El fallo de generación no es de un campo concreto: el foco va a la alerta.
    useEffect(() => {
        if (error) alertRef.current?.focus();
    }, [error]);

    const handleGenerate = async () => {
        // El Reintentar del toast puede llegar con una generación en curso.
        if (loading) return;
        setError(null);
        setLoading(true);
        setResult(null);
        try {
            const generated = await generateWorkProduct({
                product_type: productType,
                ticker: ticker.trim() || null,
                years: Math.min(20, Math.max(1, Number(years) || 10)),
            });
            setResult(generated);
            toast.success(t('workProducts.generated'));
        } catch (cause) {
            // Aviso persistente siempre; el toast solo cuando aporta una acción (Reintentar/Recargar) o es informativo.
            setError(getFriendlyErrorMessage(cause, { locale }));
            const kind = classifyError(cause);
            if (kind === 'offline' || kind === 'rate_limited' || kind === 'stale' || kind === 'duplicate') showErrorToast(cause, { onRetry: () => void generateRef.current() });
        } finally {
            setLoading(false);
        }
    };
    useEffect(() => {
        generateRef.current = handleGenerate;
    });

    return (
        <DialogContent className="surface-elevated border-gray-700/70 bg-surface-1 max-h-[90dvh] overflow-y-auto">
            <DialogHeader>
                <DialogTitle className="text-gray-100">{t('workProducts.title')}</DialogTitle>
                <DialogDescription className="text-gray-400">
                    {t('workProducts.description')}
                </DialogDescription>
            </DialogHeader>

            <div className="mt-4 space-y-4">
                <div className="space-y-2">
                    <Label htmlFor="wp-type" className="text-gray-300">{t('workProducts.typeLabel')}</Label>
                    <Select value={productType} onValueChange={(value) => { setError(null); setProductType(value as WorkProductType); }}>
                        <SelectTrigger id="wp-type" className="border-gray-700/80 bg-surface-2 text-gray-100">
                            <SelectValue />
                        </SelectTrigger>
                        <SelectContent className="border-gray-700/70 bg-surface-2">
                            {PRODUCT_TYPES.map((type) => (
                                <SelectItem key={type.value} value={type.value} className="text-gray-200">
                                    {t(type.labelKey)}
                                </SelectItem>
                            ))}
                        </SelectContent>
                    </Select>
                </div>

                <div className="space-y-2">
                    <Label htmlFor="wp-ticker" className="text-gray-300">
                        Ticker <span className="text-gray-500">{t('workProducts.optional')}</span>
                    </Label>
                    <TickerSearchInput
                        id="wp-ticker"
                        value={ticker}
                        onValueChange={(value) => { setError(null); setTicker(value); }}
                        onSelect={(stock) => { setError(null); setTicker(stock.symbol); }}
                        placeholder="AAPL"
                        className="border-gray-700/80 bg-surface-2 text-gray-100"
                    />
                </div>

                <div className="space-y-2">
                    <Label htmlFor="wp-years" className="text-gray-300">{t('workProducts.yearsLabel')}</Label>
                    <Input
                        id="wp-years"
                        type="number"
                        inputMode="numeric"
                        min={1}
                        max={20}
                        value={years}
                        onChange={(event) => { setError(null); setYears(event.target.value); }}
                        className="border-gray-700/80 bg-surface-2 tabular-nums text-gray-100 max-sm:min-h-11"
                    />
                </div>

                {error ? <p id="wp-error" role="alert" tabIndex={-1} ref={alertRef} className="text-xs text-gray-400">{error}</p> : null}
                {/* QA /research: el texto no puede desaparecer mientras
                    genera (quedaba una barra teal vacía): el primario y la
                    etiqueta siempre presentes junto al spinner. */}
                <Button onClick={handleGenerate} disabled={loading} aria-busy={loading} className="w-full gap-2">
                    {loading && <Loader2 aria-hidden="true" className="h-4 w-4 animate-spin" />}
                    <span>{loading ? t('workProducts.generating') : t('workProducts.generate')}</span>
                </Button>

                {result && (
                    <div>
                        <p className="mb-2 text-xs font-semibold uppercase tracking-wide text-gray-500">{t('workProducts.result')}</p>
                        <div className="max-h-96 overflow-auto rounded-lg border border-gray-700/60 bg-surface-2/50 p-4 text-sm text-gray-300">
                            {typeof result.markdown === 'string' && result.markdown.trim() ? (
                                <ThesisMarkdown content={result.markdown} locale={locale} />
                            ) : (
                                <p className="text-gray-500">{t('workProducts.emptyContent')}</p>
                            )}
                        </div>
                    </div>
                )}
            </div>
        </DialogContent>
    );
}
