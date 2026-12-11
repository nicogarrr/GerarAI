'use client';

import { useEffect, useRef, useState } from 'react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { Loader2, Search } from 'lucide-react';

import { Input } from '@/components/ui/input';
import { useT } from '@/lib/i18n/client';
import type { PublicCompanyResult } from '@/lib/market/public-search';

type SearchState = 'idle' | 'loading' | 'ok' | 'error';

/**
 * Buscador público de empresas en la landing (UX-3): ticker o nombre, sin
 * registrarse. Consulta `GET /api/public/search` con debounce de 300 ms;
 * elegir un resultado abre la ficha pública `/empresa/[ticker]` (precio y
 * explicación del veredicto; la valoración completa vive dentro de la app).
 *
 * Sin resultados no se inventa nada: se dice que no hay coincidencias y se
 * sugiere probar con el ticker. Con el proveedor caído se dice que la
 * búsqueda no está disponible, no que no exista la empresa.
 */
export function PublicCompanySearch() {
  const t = useT();
  const router = useRouter();
  const [query, setQuery] = useState('');
  const [results, setResults] = useState<PublicCompanyResult[]>([]);
  const [state, setState] = useState<SearchState>('idle');
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(-1);
  const inputRef = useRef<HTMLInputElement>(null);
  const listId = 'public-company-search-list';

  useEffect(() => {
    const trimmed = query.trim();
    if (trimmed.length < 2) {
      setResults([]);
      setState('idle');
      setOpen(false);
      setActive(-1);
      return;
    }
    setState('loading');
    setOpen(true);
    const controller = new AbortController();
    const timer = setTimeout(async () => {
      try {
        const res = await fetch(`/api/public/search?q=${encodeURIComponent(trimmed)}`, {
          signal: controller.signal,
        });
        if (!res.ok) {
          setState('error');
          setResults([]);
          return;
        }
        const data = (await res.json()) as { status?: string; results?: PublicCompanyResult[] };
        if (data.status === 'error' || !Array.isArray(data.results)) {
          setState('error');
          setResults([]);
          return;
        }
        setResults(data.results);
        setState('ok');
        setActive(-1);
      } catch (err) {
        if ((err as Error)?.name === 'AbortError') return;
        setState('error');
        setResults([]);
      }
    }, 300);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [query]);

  const goTo = (symbol: string) => {
    router.push(`/empresa/${encodeURIComponent(symbol)}`);
  };

  return (
    <div className="relative mx-auto mt-7 w-full max-w-xl text-left">
      <label className="mb-2 block text-sm font-medium text-gray-300" htmlFor="public-company-search">
        {t('landing.publicSearch.label')}
      </label>
      <div className="relative">
        <Search aria-hidden="true" className="pointer-events-none absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-gray-500" />
        <Input
          aria-activedescendant={active >= 0 && results[active] ? `public-company-search-option-${active}` : undefined}
          aria-controls={listId}
          aria-expanded={open}
          autoComplete="off"
          className="h-12 w-full bg-gray-900 pl-10 text-base text-gray-100"
          id="public-company-search"
          onChange={(event) => setQuery(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === 'Escape') {
              setOpen(false);
              inputRef.current?.blur();
              return;
            }
            if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
              event.preventDefault();
              if (!results.length) return;
              setOpen(true);
              setActive((prev) => {
                const next = event.key === 'ArrowDown' ? prev + 1 : prev - 1;
                return (next + results.length) % results.length;
              });
              return;
            }
            if (event.key === 'Enter') {
              const target = active >= 0 ? results[active] : results[0];
              if (target) {
                event.preventDefault();
                goTo(target.symbol);
              }
            }
          }}
          placeholder={t('landing.publicSearch.placeholder')}
          ref={inputRef}
          role="combobox"
          type="search"
          value={query}
        />
        {state === 'loading' ? (
          <Loader2 aria-hidden="true" className="absolute right-3.5 top-1/2 h-4 w-4 -translate-y-1/2 animate-spin text-gray-500" />
        ) : null}
      </div>
      <p className="mt-2 text-xs leading-5 text-gray-500">{t('landing.publicSearch.hint')}</p>

      {open ? (
        <ul
          className="absolute inset-x-0 top-full z-30 mt-2 max-h-80 overflow-auto rounded-xl border border-gray-700/60 bg-gray-900 shadow-xl"
          id={listId}
          role="listbox"
        >
          {state === 'loading' ? (
            <li className="px-4 py-3 text-sm text-gray-400">{t('landing.publicSearch.searching')}</li>
          ) : state === 'error' ? (
            <li className="px-4 py-3 text-sm text-gray-400">{t('landing.publicSearch.error')}</li>
          ) : results.length === 0 ? (
            <li className="px-4 py-3 text-sm text-gray-400">
              {t('landing.publicSearch.noResults', { q: query.trim() })}
            </li>
          ) : (
            results.map((result, index) => (
              <li
                className={index === active ? 'bg-gray-800' : undefined}
                id={`public-company-search-option-${index}`}
                key={result.symbol}
                role="option"
                aria-selected={index === active}
              >
                <Link
                  className="flex min-h-11 items-center justify-between gap-3 px-4 py-2.5"
                  href={`/empresa/${encodeURIComponent(result.symbol)}`}
                  onMouseEnter={() => setActive(index)}
                >
                  <span className="min-w-0">
                    <span className="block truncate text-sm font-semibold text-gray-100">{result.symbol}</span>
                    <span className="block truncate text-xs text-gray-400">{result.name}</span>
                  </span>
                  <span className="shrink-0 text-xs text-gray-500">{result.exchange}</span>
                </Link>
              </li>
            ))
          )}
        </ul>
      ) : null}
    </div>
  );
}
