import React from 'react';
import { render, screen, within } from '@testing-library/react';
import { readFileSync } from 'node:fs';
import { describe, expect, it, vi } from 'vitest';

import { LatestIrResults } from '@/components/research/LatestIrResults';
import { IR_REGISTRY } from '@/lib/ir-registry';

describe('LatestIrResults', () => {
  it('pinta el ultimo evento celebrado con sus materiales oficiales, chips de 44 px', () => {
    render(<LatestIrResults ticker="BN" today="2026-12-07" />);
    const box = screen.getByTestId('latest-ir-results');
    expect(box.textContent).toContain('Últimos resultados');
    const links = Array.from(box.querySelectorAll('a')).filter((a) => !a.closest('details'));
    expect(links.map((a) => a.textContent)).toEqual(['Página del evento en IR', 'Presentación', 'Webcast', 'Grabación']);
    const event = IR_REGISTRY.BN.events[0];
    expect(links.map((a) => a.getAttribute('href'))).toEqual([event.url, ...(event.assets ?? []).map((a) => a.url)]);
    for (const a of links) {
      expect(a.className).toMatch(/\bmin-h-11\b/);
      expect(a.getAttribute('rel')).toBe('noopener noreferrer');
      expect(a.getAttribute('target')).toBe('_blank');
    }
  });

  it('no pinta un material cuyo expires ya paso (replay de 90 dias) y no repite claves', () => {
    const err = vi.spyOn(console, 'error').mockImplementation(() => {});
    const { unmount } = render(<LatestIrResults ticker="BN" today="2027-02-09" />);
    expect(Array.from(screen.getByTestId('latest-ir-results').querySelectorAll('a')).filter((a) => !a.closest('details')).map((a) => a.textContent)).toEqual(['Página del evento en IR', 'Presentación', 'Webcast', 'Grabación']);
    unmount();
    render(<LatestIrResults ticker="BN" today="2027-02-10" />);
    expect(Array.from(screen.getByTestId('latest-ir-results').querySelectorAll('a')).filter((a) => !a.closest('details')).map((a) => a.textContent)).toEqual(['Página del evento en IR', 'Presentación', 'Webcast']);
    expect(err.mock.calls.filter((c) => String(c[0]).includes('same key'))).toEqual([]);
    err.mockRestore();
  });

  it('un evento anterior muestra grabacion y transcripcion oficiales', () => {
    render(<LatestIrResults ticker="BN" today="2026-11-11" />);
    const labels = Array.from(screen.getByTestId('latest-ir-results').querySelectorAll('a')).filter((a) => !a.closest('details')).map((a) => a.textContent);
    expect(labels).toEqual(['Página del evento en IR', 'Grabación', 'Transcripción']);
  });

  it('sin entrada o sin evento pasado no pinta nada', () => {
    const a = render(<LatestIrResults ticker="NO_EXISTE" today="2026-12-07" />);
    expect(a.container.innerHTML).toBe('');
    const b = render(<LatestIrResults ticker="BN" today="2026-08-12" />);
    expect(b.container.innerHTML).toBe('');
  });

  it('en inglés usa las etiquetas en inglés', () => {
    render(<LatestIrResults ticker="BN" today="2026-11-11" locale="en" />);
    const box = screen.getByTestId('latest-ir-results');
    expect(box.textContent).toContain('Latest results');
    expect(Array.from(box.querySelectorAll('a')).map((a) => a.textContent)).toEqual(['Event page on IR', 'Recording', 'Transcript']);
  });

  it('META: agrupa solo los periodos anteriores y cada enlace pertenece al evento correspondiente', () => {
    render(<LatestIrResults ticker="META" today="2026-12-15" />);
    const history = screen.getByTestId('prior-ir-results');
    expect(history.hasAttribute('open')).toBe(false);
    expect(history.querySelector('summary')?.textContent).toContain('Ver historial');
    // jsdom no implementa la acción por defecto de <summary>; el gesto se prueba en Chromium.
    history.setAttribute('open', '');
    const items = within(history).getAllByRole('listitem');
    expect(items).toHaveLength(2);
    expect(items.map((item) => within(item).getByRole('heading').textContent)).toEqual([
      expect.stringContaining('T2 2026'), expect.stringContaining('T1 2026'),
    ]);
    items.forEach((item, i) => {
      const event = IR_REGISTRY.META.events[i + 1];
      expect(within(item).getAllByRole('link').map((link) => link.getAttribute('href')))
        .toEqual([event.url, ...(event.assets ?? []).map((asset) => asset.url)]);
    });
    expect(screen.getByTestId('latest-ir-results').textContent).toContain('T3 2026');
  });

  it('no muestra historial si solo hay un periodo, aunque un emisor tenga dos eventos del mismo periodo', () => {
    const meta = render(<LatestIrResults ticker="META" today="2026-06-15" />);
    expect(screen.queryByTestId('prior-ir-results')).toBeNull();
    meta.unmount();
    render(<LatestIrResults ticker="BABA" today="2026-12-15" locale="en" />);
    expect(screen.getByTestId('latest-ir-results')).toBeTruthy();
    expect(screen.queryByTestId('prior-ir-results')).toBeNull();
  });

  it('no ofrece historial si el periodo anterior solo tiene retransmisión en directo o material caducado', () => {
    const ticker = 'FIXTURE_IR';
    IR_REGISTRY[ticker] = {
      ...IR_REGISTRY.META,
      events: [IR_REGISTRY.META.events[0], {
        ...IR_REGISTRY.META.events[1],
        assets: [
          { kind: 'directo', url: 'https://example.invalid/live', source: 'https://example.invalid/event' },
          { kind: 'grabacion', url: 'https://example.invalid/replay', source: 'https://example.invalid/event', expires: '2026-12-15' },
        ],
      }],
    };
    try {
      render(<LatestIrResults ticker={ticker} today="2026-12-15" />);
      expect(screen.getByTestId('latest-ir-results')).toBeTruthy();
      expect(screen.queryByTestId('prior-ir-results')).toBeNull();
    } finally {
      delete IR_REGISTRY[ticker];
    }
  });

  it('historial META: dos transcripciones del mismo periodo se distinguen por el nombre exacto del archivo', () => {
    render(<LatestIrResults ticker="META" today="2026-12-15" />);
    const history = screen.getByTestId('prior-ir-results');
    const q2 = within(history).getAllByRole('listitem')[0];
    const transcripts = within(q2).getAllByRole('link').filter((l) => l.textContent?.startsWith('Transcripción'));
    expect(transcripts).toHaveLength(2);
    const names = transcripts.map((l) => l.textContent ?? '');
    expect(new Set(names).size).toBe(2);
    const assets = IR_REGISTRY.META.events[1].assets ?? [];
    expect(transcripts.map((l) => l.getAttribute('href'))).toEqual(assets.filter((a) => a.kind === 'transcripcion').map((a) => a.url));
    expect(names[0]).toContain('META-Q2-2026-Earnings-Call-Transcript.pdf');
    expect(names[1]).toContain('META-Q2-2026-Follow-Up-Call-Transcript.pdf');
    // La tarjeta del ultimo queda intacta: mismas etiquetas genericas que en la base, sin desambiguador.
    const latest = Array.from(screen.getByTestId('latest-ir-results').querySelectorAll('a')).filter((a) => !a.closest('details'));
    expect(latest.map((a) => a.textContent)).toEqual([
      'Página del evento en IR',
      ...(IR_REGISTRY.META.events[0].assets ?? []).map((a) => ({ presentacion: 'Presentación', directo: 'Directo', webcast: 'Webcast', grabacion: 'Grabación', transcripcion: 'Transcripción' } as const)[a.kind]),
    ]);
  });

  it('historial ASTS: destino duplicado se enlaza una vez y la pagina IR compartida se etiqueta como generica', () => {
    render(<LatestIrResults ticker="ASTS" today="2026-12-15" />);
    // Ultimo intacto: webcast y grabacion con el mismo destino, como en la base.
    const latest = Array.from(screen.getByTestId('latest-ir-results').querySelectorAll('a')).filter((a) => !a.closest('details'));
    expect(latest.map((a) => a.textContent)).toEqual(['Página del evento en IR', 'Webcast', 'Grabación']);
    expect(latest[1].getAttribute('href')).toBe(latest[2].getAttribute('href'));
    const t2 = IR_REGISTRY.ASTS.events[1];
    const dupUrl = (t2.assets ?? [])[0].url;
    expect((t2.assets ?? [])[2].url).toBe(dupUrl);
    expect(t2.url).toBe(IR_REGISTRY.ASTS.events[0].url);
    const item = within(screen.getByTestId('prior-ir-results')).getAllByRole('listitem')[0];
    const links = within(item).getAllByRole('link');
    expect(links.filter((a) => a.getAttribute('href') === dupUrl)).toHaveLength(1);
    expect(links.map((a) => a.textContent)).toEqual(['Relación con inversores', 'Webcast', 'Presentación']);
  });

  it('historial en ingles: etiqueta generica IR y desambiguador de archivo', () => {
    render(<LatestIrResults ticker="ASTS" today="2026-12-15" locale="en" />);
    const item = within(screen.getByTestId('prior-ir-results')).getAllByRole('listitem')[0];
    expect(within(item).getAllByRole('link').map((a) => a.textContent)).toEqual(['Investor relations', 'Webcast', 'Presentation']);
  });

  it('historial BN: una sola transcripcion no lleva desambiguador y la pagina del periodo es propia', () => {
    render(<LatestIrResults ticker="BN" today="2026-12-15" />);
    const item = within(screen.getByTestId('prior-ir-results')).getAllByRole('listitem')[0];
    expect(within(item).getAllByRole('link').map((a) => a.textContent)).toEqual(['Página del evento en IR', 'Grabación', 'Transcripción']);
  });

  it('historial: mismo nombre de archivo en rutas distintas se distingue por host/ruta verificable', () => {
    const ticker = 'FIXTURE_IR2';
    IR_REGISTRY[ticker] = {
      ...IR_REGISTRY.META,
      events: [IR_REGISTRY.META.events[0], {
        ...IR_REGISTRY.META.events[1],
        assets: [
          { kind: 'transcripcion', url: 'https://ir.example.com/2026/q2/transcript.pdf', source: 'https://ir.example.com/q2' },
          { kind: 'transcripcion', url: 'https://ir.example.com/2026/q1/transcript.pdf', source: 'https://ir.example.com/q2' },
        ],
      }],
    };
    try {
      render(<LatestIrResults ticker={ticker} today="2026-12-15" />);
      const item = within(screen.getByTestId('prior-ir-results')).getAllByRole('listitem')[0];
      const links = within(item).getAllByRole('link').filter((l) => l.textContent?.startsWith('Transcripción'));
      const names = links.map((l) => l.textContent ?? '');
      expect(new Set(names).size).toBe(2);
      expect(names[0]).toContain('ir.example.com/2026/q2/transcript.pdf');
      expect(names[1]).toContain('ir.example.com/2026/q1/transcript.pdf');
      expect(links.map((l) => l.getAttribute('href'))).toEqual([
        'https://ir.example.com/2026/q2/transcript.pdf',
        'https://ir.example.com/2026/q1/transcript.pdf',
      ]);
    } finally {
      delete IR_REGISTRY[ticker];
    }
  });

  it('historial: destinos que solo difieren en la query usan ordinal neutro localizado y no exponen la query', () => {
    const ticker = 'FIXTURE_IR3';
    IR_REGISTRY[ticker] = {
      ...IR_REGISTRY.META,
      events: [IR_REGISTRY.META.events[0], {
        ...IR_REGISTRY.META.events[1],
        assets: [
          { kind: 'webcast', url: 'https://webcast.example.com/?id=a', source: 'https://ir.example.com/q2' },
          { kind: 'webcast', url: 'https://webcast.example.com/?id=b', source: 'https://ir.example.com/q2' },
        ],
      }],
    };
    try {
      render(<LatestIrResults ticker={ticker} today="2026-12-15" />);
      const item = within(screen.getByTestId('prior-ir-results')).getAllByRole('listitem')[0];
      const links = within(item).getAllByRole('link').filter((l) => l.textContent?.startsWith('Webcast'));
      const names = links.map((l) => l.textContent ?? '');
      expect(new Set(names).size).toBe(2);
      expect(names[0]).toContain('Fuente 1');
      expect(names[1]).toContain('Fuente 2');
      for (const n of names) expect(n).not.toContain('?');
      expect(links.map((l) => l.getAttribute('href'))).toEqual([
        'https://webcast.example.com/?id=a',
        'https://webcast.example.com/?id=b',
      ]);
    } finally {
      delete IR_REGISTRY[ticker];
    }
  });

  it('historial: escape invalido en la URL no expone el href crudo; ordinal neutro ES/EN', () => {
    const ticker = 'FIXTURE_IR4';
    IR_REGISTRY[ticker] = {
      ...IR_REGISTRY.META,
      events: [IR_REGISTRY.META.events[0], {
        ...IR_REGISTRY.META.events[1],
        assets: [
          { kind: 'transcripcion', url: 'https://ir.example.com/%zz?tok=1', source: 'https://ir.example.com/q2' },
          { kind: 'transcripcion', url: 'https://ir.example.com/%zz?tok=2', source: 'https://ir.example.com/q2' },
        ],
      }],
    };
    try {
      const es = render(<LatestIrResults ticker={ticker} today="2026-12-15" />);
      let item = within(screen.getByTestId('prior-ir-results')).getAllByRole('listitem')[0];
      let links = within(item).getAllByRole('link').filter((l) => l.textContent?.startsWith('Transcripción'));
      let names = links.map((l) => l.textContent ?? '');
      expect(new Set(names).size).toBe(2);
      expect(names[0]).toContain('Fuente 1');
      expect(names[1]).toContain('Fuente 2');
      for (const n of names) {
        expect(n).not.toContain('%zz');
        expect(n).not.toContain('?');
      }
      expect(links.map((l) => l.getAttribute('href'))).toEqual([
        'https://ir.example.com/%zz?tok=1',
        'https://ir.example.com/%zz?tok=2',
      ]);
      es.unmount();
      render(<LatestIrResults ticker={ticker} today="2026-12-15" locale="en" />);
      item = within(screen.getByTestId('prior-ir-results')).getAllByRole('listitem')[0];
      links = within(item).getAllByRole('link').filter((l) => l.textContent?.startsWith('Transcript'));
      names = links.map((l) => l.textContent ?? '');
      expect(new Set(names).size).toBe(2);
      expect(names[0]).toContain('Source 1');
      expect(names[1]).toContain('Source 2');
      for (const n of names) {
        expect(n).not.toContain('%zz');
        expect(n).not.toContain('?');
      }
    } finally {
      delete IR_REGISTRY[ticker];
    }
  });

  it('historial EN: destinos que solo difieren en la query usan ordinal localizado y no exponen la query', () => {
    const ticker = 'FIXTURE_IR5';
    IR_REGISTRY[ticker] = {
      ...IR_REGISTRY.META,
      events: [IR_REGISTRY.META.events[0], {
        ...IR_REGISTRY.META.events[1],
        assets: [
          { kind: 'webcast', url: 'https://webcast.example.com/?id=a', source: 'https://ir.example.com/q2' },
          { kind: 'webcast', url: 'https://webcast.example.com/?id=b', source: 'https://ir.example.com/q2' },
        ],
      }],
    };
    try {
      render(<LatestIrResults ticker={ticker} today="2026-12-15" locale="en" />);
      const item = within(screen.getByTestId('prior-ir-results')).getAllByRole('listitem')[0];
      const names = within(item).getAllByRole('link').filter((l) => l.textContent?.startsWith('Webcast')).map((l) => l.textContent ?? '');
      expect(new Set(names).size).toBe(2);
      expect(names[0]).toContain('Source 1');
      expect(names[1]).toContain('Source 2');
      for (const n of names) expect(n).not.toContain('?');
    } finally {
      delete IR_REGISTRY[ticker];
    }
  });

  it('historial de la primera ampliacion curada: UBER/NFLX/AMZN muestran su T2 2026 con enlaces oficiales verificados', () => {
    const uber = render(<LatestIrResults ticker="UBER" today="2026-12-15" />);
    let item = within(screen.getByTestId('prior-ir-results')).getAllByRole('listitem')[0];
    expect(within(item).getByRole('heading').textContent).toContain('T2 2026');
    // El stream q4inc del T2 (misma URL que el replay, ventana oficial de 90 d ya pasada,
    // solo carcasa HTML) no se enlaza: quedan pagina del evento y PDFs oficiales.
    expect(within(item).getAllByRole('link').map((a) => a.textContent)).toEqual(['Página del evento en IR', 'Presentación', 'Transcripción']);
    expect(within(item).getAllByRole('link').map((a) => a.getAttribute('href'))).toEqual([
      IR_REGISTRY.UBER.events[1].url,
      'https://s23.q4cdn.com/407969754/files/doc_earnings/2026/q2/supplemental-info/Uber-Q2-26-Earnings-Supplemental-Data.pdf',
      'https://s23.q4cdn.com/407969754/files/doc_events/2026/Aug/05/Uber-Q2-26-Earnings-Call-Transcript.pdf',
    ]);
    uber.unmount();
    const nflx = render(<LatestIrResults ticker="NFLX" today="2026-12-15" />);
    item = within(screen.getByTestId('prior-ir-results')).getAllByRole('listitem')[0];
    expect(within(item).getByRole('heading').textContent).toContain('T2 2026');
    expect(within(item).getAllByRole('link').map((a) => a.textContent)).toEqual(['Página del evento en IR', 'Webcast', 'Transcripción']);
    nflx.unmount();
    render(<LatestIrResults ticker="AMZN" today="2026-12-15" />);
    item = within(screen.getByTestId('prior-ir-results')).getAllByRole('listitem')[0];
    expect(within(item).getByRole('heading').textContent).toContain('T2 2026');
    expect(within(item).getAllByRole('link').map((a) => a.textContent)).toEqual(['Página del evento en IR', 'Grabación']);
  });

  it('historial lote 2: TSLA, NVDA, RKLB y WOSG.L muestran su periodo anterior verificado', () => {
    const tsla = render(<LatestIrResults ticker="TSLA" today="2026-12-15" />);
    let item = within(screen.getByTestId('prior-ir-results')).getAllByRole('listitem')[0];
    expect(within(item).getByRole('heading').textContent).toContain('T2 2026');
    // La pagina oficial del evento fechada (webcast) se enlaza como pagina del evento;
    // sin chip de webcast al no poder certificarse la reproduccion.
    expect(within(item).getAllByRole('link').map((a) => a.textContent)).toEqual(['Página del evento en IR', 'Presentación']);
    expect(within(item).getAllByRole('link').map((a) => a.getAttribute('href'))).toEqual([
      'https://ir.tesla.com/webcast-2026-07-22',
      'https://assets-ir.tesla.com/tesla-contents/IR/TSLA-Q2-2026-Update.pdf',
    ]);
    tsla.unmount();
    const nvda = render(<LatestIrResults ticker="NVDA" today="2026-12-15" />);
    item = within(screen.getByTestId('prior-ir-results')).getAllByRole('listitem')[0];
    expect(within(item).getByRole('heading').textContent).toContain('T2 fiscal 2027');
    // Sin deck publicado ni reproduccion vigente del webcast: solo evento y transcripcion.
    expect(within(item).getAllByRole('link').map((a) => a.textContent)).toEqual(['Página del evento en IR', 'Transcripción']);
    expect(within(item).getAllByRole('link').map((a) => a.getAttribute('href'))).toEqual([
      IR_REGISTRY.NVDA.events[1].url,
      'https://s201.q4cdn.com/141608511/files/content_files/TRANSCRIPT_-NVIDIA-Corp-NVDA-US-Q2-2027-Earnings-Call-26-August-2026-5_00-PM-ET.pdf',
    ]);
    nvda.unmount();
    const rklb = render(<LatestIrResults ticker="RKLB" today="2026-12-15" />);
    item = within(screen.getByTestId('prior-ir-results')).getAllByRole('listitem')[0];
    expect(within(item).getByRole('heading').textContent).toContain('T2 2026');
    expect(within(item).getAllByRole('link').map((a) => a.textContent)).toEqual(['Página del evento en IR', 'Presentación']);
    rklb.unmount();
    render(<LatestIrResults ticker="WOSG.L" today="2026-12-15" />);
    item = within(screen.getByTestId('prior-ir-results')).getAllByRole('listitem')[0];
    expect(within(item).getByRole('heading').textContent).toContain('F2026');
    expect(within(item).getAllByRole('link').map((a) => a.textContent)).toEqual(['Página del evento en IR', 'Presentación', 'Transcripción']);
  });

  it('historial lote 3: GCC.MX, SFC.TO, ONDS y ZETA muestran su T2 2026 verificado', () => {
    const gcc = render(<LatestIrResults ticker="GCC.MX" today="2026-12-15" />);
    let item = within(screen.getByTestId('prior-ir-results')).getAllByRole('listitem')[0];
    expect(within(item).getByRole('heading').textContent).toContain('T2 2026');
    // La pagina trimestral es compartida entre periodos: etiqueta generica existente.
    expect(within(item).getAllByRole('link').map((a) => a.textContent)).toEqual(['Relación con inversores', 'Presentación', 'Transcripción']);
    gcc.unmount();
    const sfc = render(<LatestIrResults ticker="SFC.TO" today="2026-12-15" />);
    item = within(screen.getByTestId('prior-ir-results')).getAllByRole('listitem')[0];
    expect(within(item).getByRole('heading').textContent).toContain('T2 2026');
    expect(within(item).getAllByRole('link').map((a) => a.textContent)).toEqual(['Página del evento en IR', 'Presentación']);
    sfc.unmount();
    const onds = render(<LatestIrResults ticker="ONDS" today="2026-12-15" />);
    item = within(screen.getByTestId('prior-ir-results')).getAllByRole('listitem')[0];
    expect(within(item).getByRole('heading').textContent).toContain('T2 2026');
    expect(within(item).getAllByRole('link').map((a) => a.textContent)).toEqual(['Página del evento en IR', 'Presentación']);
    onds.unmount();
    render(<LatestIrResults ticker="ZETA" today="2026-12-15" />);
    item = within(screen.getByTestId('prior-ir-results')).getAllByRole('listitem')[0];
    expect(within(item).getByRole('heading').textContent).toContain('T2 2026');
    expect(within(item).getAllByRole('link').map((a) => a.textContent)).toEqual(['Página del evento en IR', 'Presentación']);
    expect(within(item).getAllByRole('link').map((a) => a.getAttribute('href'))).toEqual([
      IR_REGISTRY.ZETA.events[1].url,
      'https://s25.q4cdn.com/525061491/files/doc_events/2026/08/1/2Q-26-Earnings-Supplemental_Final-1.pdf',
    ]);
  });

  it('historial lote 4: REXR muestra su T2 2026 verificado', () => {
    render(<LatestIrResults ticker="REXR" today="2026-12-15" />);
    const item = within(screen.getByTestId('prior-ir-results')).getAllByRole('listitem')[0];
    expect(within(item).getByRole('heading').textContent).toContain('T2 2026');
    expect(within(item).getAllByRole('link').map((a) => a.textContent)).toEqual(['Página del evento en IR', 'Presentación']);
    expect(within(item).getAllByRole('link').map((a) => a.getAttribute('href'))).toEqual([
      IR_REGISTRY.REXR.events[1].url,
      'https://d1io3yog0oux5.cloudfront.net/_2e60b8f9a5b854d8357d75bccf0b72c6/rexfordindustrial/db/944/9725/earnings_presentation/Earnings+Deck+Q2+2026+vF.pdf',
    ]);
  });

  it('la ficha lo monta en la seccion de eventos, junto al panel de eventos', () => {
    const page = readFileSync('app/(root)/research/[ticker]/page.tsx', 'utf8');
    expect(page).toMatch(/optionalSection\('eventos'[^\n]*<CompanyEventsSources[\s\S]{0,350}Europe\/Madrid/);
  });

  describe('aviso de material posterior sin enlace', () => {
    const NO_POST = 'latest-ir-no-post';

    it('evento pasado con directo/presentacion pero sin grabacion ni transcripcion: aviso que no afirma "no publicado"', () => {
      render(<LatestIrResults ticker="RKLB" today="2026-12-08" />);
      const note = screen.getByTestId(NO_POST);
      expect(note.textContent).toContain('Sin enlace vigente a grabación ni transcripción');
      expect(note.textContent).toContain('no significa que no estén publicadas');
    });

    it('en ingles', () => {
      render(<LatestIrResults ticker="RKLB" today="2026-12-08" locale="en" />);
      expect(screen.getByTestId(NO_POST).textContent).toContain('does not mean they are unpublished');
    });

    it('el mismo dia del evento no se avisa (aun no se espera material posterior)', () => {
      render(<LatestIrResults ticker="RKLB" today="2026-11-09" />);
      expect(screen.queryByTestId(NO_POST)).toBeNull();
    });

    it('con grabacion o transcripcion vigente no se avisa', () => {
      render(<LatestIrResults ticker="BN" today="2026-12-07" />);
      expect(screen.queryByTestId(NO_POST)).toBeNull();
    });

    it('si la grabacion caduco (expires) y no queda otro material posterior, se avisa', () => {
      render(<LatestIrResults ticker="BN" today="2027-02-10" />);
      expect(screen.getByTestId(NO_POST)).toBeTruthy();
    });

    it('un evento con transcripcion pero sin grabacion no se avisa', () => {
      render(<LatestIrResults ticker="META" today="2026-05-01" />);
      expect(Array.from(screen.getByTestId('latest-ir-results').querySelectorAll('a')).filter((a) => !a.closest('details')).map((a) => a.textContent)).toEqual(['Página del evento en IR', 'Presentación', 'Transcripción']);
      expect(screen.queryByTestId(NO_POST)).toBeNull();
    });
  });
});
