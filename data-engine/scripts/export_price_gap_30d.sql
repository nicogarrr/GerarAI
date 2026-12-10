-- Read-only export. The UTC cutoff matches the strict > cutoff in the audit.
BEGIN READ ONLY;
SET LOCAL statement_timeout = '12s';
SET LOCAL TIME ZONE 'UTC';
COPY (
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
    WHERE usable.date IS NULL OR usable.date <= current_date - 30
    ORDER BY c.exchange, c.ticker, c.id
) TO STDOUT WITH (FORMAT csv, HEADER true);
ROLLBACK;
