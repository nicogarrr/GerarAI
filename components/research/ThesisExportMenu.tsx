"use client";

import { useT } from "@/lib/i18n/client";
import { BookOpen, FileDown, FileText, PackageCheck } from "lucide-react";

import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";

/**
 * Salidas de la tesis: leerla bien (pagina dedicada imprimible) y
 * descargarla en PDF o Markdown de la version PUBLICADA. El vault Obsidian
 * completo sigue en /export; el menu ofrece «Leer la tesis», «Descargar PDF»
 * y «Descargar Markdown».
 */
export default function ThesisExportMenu({
  ticker,
  hasPublished,
  publishedVersionId = null,
  publishedVersion = null,
  latestDraftVersion = null,
  sharedPublishedVersion = null,
}: {
  ticker: string;
  /** Sin versión publicada solo se ofrece el PDF del borrador. */
  hasPublished: boolean;
  /** Id exacto de la versión publicada: el paquete verificable va fijado a ella. */
  publishedVersionId?: number | null;
  publishedVersion?: number | null;
  /** Versión más reciente en borrador, para nombrarla en la explicación. */
  latestDraftVersion?: number | null;
  /** Versión publicada que se ve pero es de OTRO workspace (solo lectura). */
  sharedPublishedVersion?: number | null;
}) {
  const t = useT();
  const encoded = encodeURIComponent(ticker);
  const hasDraft = latestDraftVersion !== null;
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
      href={hasPublished ? `/api/thesis/${encoded}/pdf` : `/api/thesis/${encoded}/pdf?draft=1`}
      title={hasPublished ? undefined : draftTitle}
    >
      <FileDown className="h-4 w-4" />
      {hasPublished ? t('research.thesisExport.pdf') : draftLabel}
    </a>
  ) : null;
  if (!hasPublished) return pdfButton;
  return (
    <>
    {pdfButton}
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
