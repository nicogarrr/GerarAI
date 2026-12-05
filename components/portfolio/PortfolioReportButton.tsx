'use client';

import { FileDown } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { useT } from '@/lib/i18n/client';

/** Descarga el informe de cartera en PDF (enlace directo: el navegador gestiona la descarga). */
export default function PortfolioReportButton() {
    const ti = useT();
    return (
        <Button
            asChild
            variant="outline"
            size="icon"
            className="h-11 w-11 shrink-0 border-gray-600 text-gray-200 hover:bg-gray-700 sm:h-9 sm:w-9"
        >
            <a href="/api/portfolio/report/pdf" download aria-label={ti('portfolio.report.aria')} title={ti('portfolio.report.title')}>
                <FileDown aria-hidden="true" className="h-4 w-4" />
            </a>
        </Button>
    );
}
