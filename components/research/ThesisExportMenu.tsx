"use client";

import { useT } from "@/lib/i18n/client";
import { BookOpen, FileDown, FileSpreadsheet, FileText, PackageCheck } from "lucide-react";
import { toCsvTable, downloadCsv } from "@/lib/export/download-csv";
import { buildXlsx, downloadBytes, type ExportRow } from "@/lib/export/table-export";

import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";

/**
 * Salidas de la tesis: leerla bien (pagina dedicada imprimible) y
 * descargarla en PDF, EPUB o Markdown de la versión PUBLICADA propia.
 */
export default function ThesisExportMenu({
  ticker,
  hasPublished,
  publishedVersionId = null,
  publishedVersion = null,
  latestDraftVersion = null,
  sharedPublishedVersion = null,
  exportRows = null,
}: {
  ticker: string;
  /** Publicada del historial propio; una compartida no activa las descargas. */
  hasPublished: boolean;
  /** Id exacto de la versión publicada: el paquete verificable va fijado a ella. */
  publishedVersionId?: number | null;
  publishedVersion?: number | null;
  /** Versión más reciente en borrador, para nombrarla en la explicación. */
  latestDraftVersion?: number | null;
  /** Versión publicada que se ve pero es de OTRO workspace (solo lectura). */
  sharedPublishedVersion?: number | null;
  /** Resumen de la ficha (campo/valor) ya cargado en la página: CSV/Excel
      sin pedir nada más; el PDF sigue siendo el de la tesis. */
  exportRows?: ExportRow[] | null;
}) {
  const t = useT();
  const encoded = encodeURIComponent(ticker);
  const hasDraft = latestDraftVersion !== null && Number.isInteger(latestDraftVersion) && latestDraftVersion > 0 && latestDraftVersion <= 2_147_483_647;
  const sharedNote = sharedPublishedVersion !== null && !hasPublished;
  // Sin versión no hay etiqueta que nombrar: el botón solo existe con
  // borrador (hasDraft) o publicada, y nunca se inventa una «v0».
  const draftTitle = latestDraftVersion === null
    ? undefined
    : sharedNote && sharedPublishedVersion !== null
      ? t('research.thesisAudio.pdfSharedTitle', { draft: latestDraftVersion, published: sharedPublishedVersion })
      : t('research.thesisExport.pdfDraftTitle', { version: latestDraftVersion });
  const draftLabel = latestDraftVersion === null
    ? t('research.thesisExport.pdf')
    : sharedNote
      ? t('research.thesisAudio.pdfSharedLabel', { draft: latestDraftVersion })
      : t('research.thesisExport.pdfDraftLabel', { version: latestDraftVersion });
  const pdfButton = hasPublished || hasDraft ? (
    <a
      className="inline-flex min-h-[44px] items-center gap-2 rounded-md border border-teal-700 px-4 py-2 text-sm font-medium text-teal-200 transition hover:bg-teal-950/40 sm:min-h-0"
      download
      href={hasPublished ? `/api/thesis/${encoded}/pdf` : `/api/thesis/${encoded}/pdf?draft=1&draft_version=${latestDraftVersion}`}
      title={hasPublished ? undefined : draftTitle}
    >
      <FileDown className="h-4 w-4" />
      {hasPublished ? t('research.thesisExport.pdf') : draftLabel}
    </a>
  ) : null;
  const tableButtons = exportRows && exportRows.length > 0 ? (
    <>
      <button
        type="button"
        className="inline-flex min-h-[44px] items-center gap-2 rounded-md border border-gray-700 px-4 py-2 text-sm font-medium text-gray-200 transition hover:border-teal-700 hover:text-teal-200 sm:min-h-0"
        onClick={() => downloadCsv(
          toCsvTable([t('research.thesisExport.field'), t('research.thesisExport.value')], exportRows),
          `ficha-${ticker}.csv`,
        )}
      >
        <FileSpreadsheet className="h-4 w-4" />
        {t('research.thesisExport.csv')}
      </button>
      <button
        type="button"
        className="inline-flex min-h-[44px] items-center gap-2 rounded-md border border-gray-700 px-4 py-2 text-sm font-medium text-gray-200 transition hover:border-teal-700 hover:text-teal-200 sm:min-h-0"
        onClick={() => downloadBytes(
          buildXlsx([t('research.thesisExport.field'), t('research.thesisExport.value')], exportRows),
          `ficha-${ticker}.xlsx`,
          'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        )}
      >
        <FileSpreadsheet className="h-4 w-4" />
        {t('research.thesisExport.excel')}
      </button>
    </>
  ) : null;
  if (!hasPublished) return (<>{pdfButton}{tableButtons}</>);
  return (
    <>
    {pdfButton}
    {tableButtons}
    <DropdownMenu>
      <DropdownMenuTrigger className="inline-flex min-h-[44px] items-center gap-2 rounded-md border border-gray-700 px-4 py-2 text-sm font-medium text-gray-200 transition hover:border-teal-700 hover:text-teal-200 sm:min-h-0">
        <FileDown className="h-4 w-4" />
        {t('research.thesisExport.readDownload')}
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start">
        <DropdownMenuItem asChild className="min-h-[44px] sm:min-h-0">
          <a href={`/research/${encoded}?view=tesis`}>
            <BookOpen className="mr-2 h-4 w-4" />
            {t('research.thesisExport.read')}
          </a>
        </DropdownMenuItem>
        <DropdownMenuItem asChild className="min-h-[44px] sm:min-h-0">
          <a href={`/api/thesis/${encoded}/pdf`} download>
            <FileDown className="mr-2 h-4 w-4" />
            {t('research.thesisExport.pdf')}
          </a>
        </DropdownMenuItem>
        <DropdownMenuItem asChild className="min-h-[44px] sm:min-h-0">
          <a href={`/api/thesis/${encoded}/epub?published=1`} download>
            <BookOpen className="mr-2 h-4 w-4" />
            {t('research.thesisExport.epub')}
          </a>
        </DropdownMenuItem>
        <DropdownMenuItem asChild className="min-h-[44px] sm:min-h-0">
          <a href={`/api/thesis-memo/${encoded}`} download>
            <FileText className="mr-2 h-4 w-4" />
            {t('research.thesisExport.markdown')}
          </a>
        </DropdownMenuItem>
        {publishedVersionId !== null && !sharedNote ? (
          <DropdownMenuItem asChild className="min-h-[44px] sm:min-h-0">
            <a href={`/api/thesis/${encoded}/versions/${publishedVersionId}/package.zip`} download>
              <PackageCheck className="mr-2 h-4 w-4" />
              {t('research.thesisExport.package', { version: publishedVersion ?? '?' })}
            </a>
          </DropdownMenuItem>
        ) : null}
      </DropdownMenuContent>
    </DropdownMenu>
    </>
  );
}
