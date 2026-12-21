'use client';

import { useEffect, useId, useRef, useState } from 'react';

export type JournalFilingOption = { id: number; label: string; url: string };

export function JournalFilingSelect({ options, label, noneLabel, sourceLabel, selectClass }: {
  options: readonly JournalFilingOption[];
  label: string;
  noneLabel: string;
  sourceLabel: string;
  selectClass: string;
}) {
  const selectId = useId();
  const previewId = useId();
  const selectRef = useRef<HTMLSelectElement>(null);
  const [selectedId, setSelectedId] = useState('');
  const selected = options.find((option) => String(option.id) === selectedId);

  // MutationForm resets native fields after a successful save; clear the
  // preview with the same reset so it cannot describe a now-empty selection.
  useEffect(() => {
    const form = selectRef.current?.form;
    if (!form) return;
    const clearPreview = () => setSelectedId('');
    form.addEventListener('reset', clearPreview);
    return () => form.removeEventListener('reset', clearPreview);
  }, []);

  // Un nombre de archivo largo no debe dar un ancho intrínseco a la columna.
  return (
    <div className="grid min-w-0 grid-cols-1 gap-1 text-sm text-gray-300">
      <label htmlFor={selectId}>{label}</label>
      <select aria-describedby={previewId} id={selectId} name="filing_alert_id" className={`${selectClass} w-full min-w-0`}
        ref={selectRef} value={selected?.id ?? ''} onChange={(event) => setSelectedId(event.currentTarget.value)}>
        <option value="">{noneLabel}</option>
        {options.map(({ id, label: optionLabel }) => <option value={id} key={id}>{optionLabel}</option>)}
      </select>
      <div aria-live="polite" className="min-w-0" id={previewId}>
        {selected ? (
          <div className="min-w-0 rounded border border-gray-800 px-2 py-2">
            <p className="break-words text-xs">{selected.label}</p>
            <a className="mt-1 grid min-h-11 min-w-0 gap-1 text-teal-300 underline"
              href={selected.url} target="_blank" rel="noreferrer">
              <span>{sourceLabel}</span>
              <span className="break-all text-xs">{selected.url}</span>
            </a>
          </div>
        ) : null}
      </div>
    </div>
  );
}
