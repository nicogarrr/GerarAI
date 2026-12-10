-- Read-only export. The UTC cutoff matches the strict > cutoff in the audit.
BEGIN READ ONLY;
SET LOCAL statement_timeout = '12s';
SET LOCAL TIME ZONE 'UTC';
COPY (
    WITH fx_codes AS (SELECT ARRAY['AED','AFN','ALL','AMD','ANG','AOA','ARS','AUD','AWG','AZN','BAM','BBD','BDT','BGN','BHD','BIF','BMD','BND','BOB','BOV','BRL','BSD','BTN','BWP','BYN','BZD','CAD','CDF','CHE','CHF','CHW','CLF','CLP','CNH','CNY','COP','COU','CRC','CUC','CUP','CVE','CZK','DJF','DKK','DOP','DZD','EGP','ERN','ETB','EUR','FJD','FKP','GBP','GEL','GHS','GIP','GMD','GNF','GTQ','GYD','HKD','HNL','HRK','HTG','HUF','IDR','ILS','INR','IQD','IRR','ISK','JMD','JOD','JPY','KES','KGS','KHR','KMF','KPW','KRW','KWD','KYD','KZT','LAK','LBP','LKR','LRD','LSL','LYD','MAD','MDL','MGA','MKD','MMK','MNT','MOP','MRU','MUR','MVR','MWK','MXN','MXV','MYR','MZN','NAD','NGN','NIO','NOK','NPR','NZD','OMR','PAB','PEN','PGK','PHP','PKR','PLN','PYG','QAR','RON','RSD','RUB','RWF','SAR','SBD','SCR','SDG','SEK','SGD','SHP','SLE','SLL','SOS','SRD','SSP','STN','SVC','SYP','SZL','THB','TJS','TMT','TND','TOP','TRY','TTD','TWD','TZS','UAH','UGX','USD','USN','UYI','UYU','UYW','UZS','VED','VES','VND','VUV','WST','XAF','XAG','XAU','XBA','XBB','XBC','XBD','XCD','XCG','XDR','XOF','XPD','XPF','XPT','XSU','XUA','YER','ZAR','ZMW','ZWG','ZWL']::text[] AS codes)
    SELECT current_date AS as_of,
           current_date - 30 AS cutoff_exclusive,
           c.id AS company_id, c.ticker, c.exchange, c.company_type, c.currency,
           c.delisted_at, c.listing_note,
           raw.date AS last_row_date,
           usable.date AS last_positive_close_date,
           usable.source AS last_positive_close_source,
           COALESCE(raw.date > current_date - 30, false) AS has_row_in_window,
           CASE
               WHEN c.delisted_at <= now() AND NULLIF(BTRIM(c.listing_note), '') IS NOT NULL
                   THEN 'delisted_primary_evidence_recorded'
               WHEN c.delisted_at IS NOT NULL THEN 'delisting_evidence_needs_review'
               WHEN usable.date IS NULL THEN 'positive_close_not_found'
               ELSE 'positive_close_stale_cause_unverified'
           END AS classification
    FROM companies AS c
    CROSS JOIN fx_codes
    LEFT JOIN LATERAL (
        SELECT p.date FROM market_prices AS p
        WHERE p.company_id = c.id AND p.date <= current_date
        ORDER BY p.date DESC LIMIT 1
    ) AS raw ON true
    LEFT JOIN LATERAL (
        SELECT p.date, p.source FROM market_prices AS p
        WHERE p.company_id = c.id AND p.date <= current_date AND p.close > 0
        ORDER BY p.date DESC LIMIT 1
    ) AS usable ON true
    WHERE (usable.date IS NULL OR usable.date <= current_date - 30)
      -- Stock KPI: exact AAA.BBB ISO currency pairs (EUR.USD) are FX, not equities.
      -- Solo un par inequivoco, con la misma normalizacion que Python
      -- (currency._STRIP_CHARS: espacios, tabulaciones y saltos, + upper): AAA.BBB con ambos codigos ISO 4217 distintos.
      -- Una fila con ISIN (posible identificador de accion revisado) o con
      -- bolsa o tipo explicitos (company_type no placeholder) queda en el KPI
      -- como identidad en conflicto: no es FX por asuncion.
      AND NOT (upper(btrim(c.ticker, E' \t\n\r\f\v')) ~ '^[A-Z]{3}\.[A-Z]{3}$'
               AND split_part(upper(btrim(c.ticker, E' \t\n\r\f\v')), '.', 1)
                   <> split_part(upper(btrim(c.ticker, E' \t\n\r\f\v')), '.', 2)
               AND split_part(upper(btrim(c.ticker, E' \t\n\r\f\v')), '.', 1) = ANY(fx_codes.codes)
               AND split_part(upper(btrim(c.ticker, E' \t\n\r\f\v')), '.', 2) = ANY(fx_codes.codes)
               AND btrim(upper(COALESCE(c.exchange, '')), E' \t\n\r\f\v') IN ('', 'UNKNOWN')
               AND btrim(upper(COALESCE(c.company_type, '')), E' \t\n\r\f\v') IN ('', 'UNKNOWN')
               AND btrim(COALESCE(c.isin, ''), E' \t\n\r\f\v') = '')
    ORDER BY c.exchange, c.ticker, c.id
) TO STDOUT WITH (FORMAT csv, HEADER true);
ROLLBACK;
