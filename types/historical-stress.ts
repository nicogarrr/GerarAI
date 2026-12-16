export type StressWindow = {
    year: number; status: 'calculated' | 'SIN_DATOS'; reason?: string;
    return?: number; max_drawdown?: number; peak_date?: string; trough_date?: string;
    start_date?: string; end_date?: string; observations?: number;
    recovery_date?: string | null; recovery_days?: number | null;
    recovery_status?: 'recovered' | 'history_gaps' | 'not_recovered'; last_observation?: string;
    missing_tickers?: string[];
    attribution?: {
        base_date: string; end_date: string;
        contributions: Array<{ ticker: string; weight: number; return: number | null; contribution: number | null; label: string }>;
        sum_contributions: number | null; portfolio_return: number | null;
        difference: number | null; complete: boolean; sin_datos: string[];
        assumption: string;
    };
};
export type HistoricalStressReport = {
    generated_at: string; mode: 'company' | 'portfolio'; data_kind: string;
    portfolio: StressWindow[];
    weight_issues?: {
        short_positions?: string[];
        missing_valuations?: string[];
        mixed_bases?: string[];
    };
    companies: Array<{
        ticker: string; weight: number | null; weight_as_of: string | null;
        source: string; source_url: string | null; fetched_at: string | null; currency: string | null;
        windows: StressWindow[];
    }>;
};
