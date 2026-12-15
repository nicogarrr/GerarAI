"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { BookmarkPlus, Check, Link2, X } from "lucide-react";
import { useT } from "@/lib/i18n/client";
import {
    addSavedView,
    cleanSavedViewName,
    loadSavedViews,
    normalizeViewHref,
    removeSavedView,
    shareableViewUrl,
    updateSavedViews,
    type SavedView,
    type SavedViewScope,
} from "@/lib/saved-views";

/**
 * Barra compacta de vistas: copiar el enlace de la vista actual (el estado
 * ya vive en la URL) y guardarla con nombre en este navegador para volver
 * a ella. Sin ruido: dos botones y, solo si las hay, las vistas guardadas
 * de esta superficie como chips.
 *
 * `currentHref` permite a superficies cuyo estado cambia sin navegar
 * (comparador) declarar la href vigente; sin él manda la URL del navegador.
 */
export default function SavedViewsBar({
    scope,
    currentHref,
}: {
    scope: SavedViewScope;
    currentHref?: string;
}) {
    const t = useT();
    const [views, setViews] = useState<SavedView[]>([]);
    const [status, setStatus] = useState<"idle" | "copied" | "failed" | "saved" | "saveFailed" | "deleteFailed">("idle");
    const [naming, setNaming] = useState(false);
    const [name, setName] = useState("");
    // La URL vigente solo existe en el navegador: hasta montar no se pinta
    // nada, para no romper la hidratación con un HTML de servidor distinto.
    const [mounted, setMounted] = useState(false);

    useEffect(() => {
        setViews(loadSavedViews().filter((view) => view.scope === scope));
        setMounted(true);
    }, [scope]);

    const href = (() => {
        if (currentHref) {
            const [pathname, search = ""] = currentHref.split("?", 2);
            return normalizeViewHref(pathname, search);
        }
        if (typeof window === "undefined") return null;
        return normalizeViewHref(window.location.pathname, window.location.search);
    })();

    if (!mounted || !href) return null;

    const copyLink = async () => {
        const url = shareableViewUrl(window.location.origin, href);
        try {
            await navigator.clipboard.writeText(url);
            setStatus("copied");
        } catch {
            // Sin permiso de portapapeles (http, iframe): selección manual.
            try {
                const area = document.createElement("textarea");
                area.value = url;
                area.style.position = "fixed";
                area.style.opacity = "0";
                document.body.appendChild(area);
                area.select();
                const ok = document.execCommand("copy");
                area.remove();
                setStatus(ok ? "copied" : "failed");
            } catch {
                setStatus("failed");
            }
        }
    };

    const saveView = () => {
        const clean = cleanSavedViewName(name);
        if (!clean) return;
        const all = updateSavedViews((existing) => addSavedView(existing, {
            id: `${scope}:${href}`,
            name: clean,
            scope,
            href,
            createdAt: Date.now(),
        }));
        if (!all) {
            setStatus("saveFailed");
            return;
        }
        setViews(all.filter((view) => view.scope === scope));
        setName("");
        setNaming(false);
        setStatus("saved");
    };

    const deleteView = (id: string) => {
        const all = updateSavedViews((existing) => removeSavedView(existing, id));
        if (!all) {
            setStatus("deleteFailed");
            return;
        }
        setViews(all.filter((view) => view.scope === scope));
        setStatus("idle");
    };

    const buttonClass =
        "inline-flex min-h-11 items-center gap-1.5 rounded-lg border border-gray-700 px-3 text-sm text-gray-300 transition-colors hover:border-teal-700 hover:text-gray-100";

    return (
        <div className="flex flex-wrap items-center gap-2 print:hidden" data-testid="saved-views-bar">
            <button type="button" onClick={() => void copyLink()} className={buttonClass}>
                {status === "copied" ? (
                    <Check aria-hidden="true" className="h-4 w-4 text-teal-300" />
                ) : (
                    <Link2 aria-hidden="true" className="h-4 w-4" />
                )}
                {t("ui.savedViews.copyLink")}
            </button>
            {naming ? (
                <span className="inline-flex flex-wrap items-center gap-2">
                    <label className="sr-only" htmlFor={`saved-view-name-${scope}`}>
                        {t("ui.savedViews.nameLabel")}
                    </label>
                    <input
                        id={`saved-view-name-${scope}`}
                        value={name}
                        onChange={(event) => setName(event.target.value)}
                        onKeyDown={(event) => {
                            if (event.key === "Enter") saveView();
                            if (event.key === "Escape") setNaming(false);
                        }}
                        placeholder={t("ui.savedViews.namePlaceholder")}
                        maxLength={60}
                        autoFocus
                        className="min-h-11 rounded-lg border border-gray-700 bg-surface-1 px-3 text-base text-gray-100 sm:text-sm placeholder:text-gray-500"
                    />
                    <button
                        type="button"
                        onClick={saveView}
                        disabled={!cleanSavedViewName(name)}
                        className={`${buttonClass} disabled:cursor-not-allowed disabled:opacity-50`}
                    >
                        {t("ui.savedViews.save")}
                    </button>
                </span>
            ) : (
                <button type="button" onClick={() => setNaming(true)} className={buttonClass}>
                    <BookmarkPlus aria-hidden="true" className="h-4 w-4" />
                    {t("ui.savedViews.saveView")}
                </button>
            )}
            {views.map((view) => (
                <span
                    key={view.id}
                    className="inline-flex min-h-11 items-center gap-1 rounded-full border border-gray-700 pl-3 pr-1 text-sm"
                >
                    <Link
                        href={view.href}
                        aria-current={view.href === href ? "page" : undefined}
                        className={view.href === href ? "font-semibold text-teal-300" : "text-gray-200 hover:text-teal-300"}
                    >
                        {view.name}
                    </Link>
                    <button
                        type="button"
                        aria-label={t("ui.savedViews.delete", { name: view.name })}
                        onClick={() => deleteView(view.id)}
                        className="inline-flex h-11 w-11 items-center justify-center rounded-full text-gray-400 hover:bg-surface-2 hover:text-gray-100"
                    >
                        <X aria-hidden="true" className="h-4 w-4" />
                    </button>
                </span>
            ))}
            <span role="status" aria-live="polite" className="text-sm text-gray-400">
                {status === "copied"
                    ? t("ui.savedViews.copied")
                    : status === "saved"
                        ? t("ui.savedViews.saved")
                        : status === "failed"
                            ? t("ui.savedViews.copyFailed")
                            : status === "saveFailed"
                                ? t("ui.savedViews.saveFailed")
                                : status === "deleteFailed"
                                    ? t("ui.savedViews.deleteFailed")
                                    : ""}
            </span>
        </div>
    );
}
