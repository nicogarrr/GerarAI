/**
 * Profundidad real de datos por empresa
 * (GET /api/companies/{ticker}/data-depth).
 * Contrato del backend: data-engine/app/services/data_depth_service.py
 * (data_depth). Lo MEDIDO, nunca una promesa: ejercicios anuales, dias de
 * precio y transcripciones realmente guardados, con primer y ultimo dato.
 * Lo que no hay es n/d con el motivo verdadero.
 */
export type DataDepthSection = {
  status: 'ok' | 'n/d';
  note: string;
};

export type DataDepthResponse = {
  ticker: string;
  financials: DataDepthSection & {
    fiscal_years: number;
    first_fiscal_year: number | null;
    last_fiscal_year: number | null;
  };
  prices: DataDepthSection & {
    days: number;
    first_date: string | null;
    last_date: string | null;
  };
  transcripts: DataDepthSection & { count: number };
};
