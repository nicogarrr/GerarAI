/**
 * Selección de hallazgos del X-ray para pintar: solo reglas en aviso,
 * alta severidad primero. La evaluación vive en el backend
 * (portfolio_xray.py); aquí no se recalcula ningún umbral, así Cartera,
 * Alertas e Inteligencia muestran exactamente lo mismo.
 */
export type PortfolioXrayRule = {
    id: string;
    status: string;
    severity?: string;
    subject?: string | null;
    subjects?: string[];
    value?: number | null;
    threshold: number;
    unit?: string;
};

export type PortfolioXray = {
    enabled: boolean;
    as_of: string;
    base_currency: string;
    rules: PortfolioXrayRule[];
};

export function xrayFindings(xray: PortfolioXray | null | undefined): PortfolioXrayRule[] {
    if (!xray?.enabled) return [];
    return xray.rules
        .filter((rule) => rule.status === 'aviso' && rule.value != null)
        .sort((a, b) => {
            const rank = (rule: PortfolioXrayRule) => (rule.severity === 'high' ? 0 : 1);
            return rank(a) - rank(b)
                || (b.value ?? 0) / (b.threshold || 1) - (a.value ?? 0) / (a.threshold || 1);
        });
}
