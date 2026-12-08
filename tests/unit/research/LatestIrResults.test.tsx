import React from 'react';
import { render, screen } from '@testing-library/react';
import { readFileSync } from 'node:fs';
import { describe, expect, it, vi } from 'vitest';

import { LatestIrResults } from '@/components/research/LatestIrResults';
import { IR_REGISTRY } from '@/lib/ir-registry';

describe('LatestIrResults', () => {
  it('pinta el ultimo evento celebrado con sus materiales oficiales, chips de 44 px', () => {
    render(<LatestIrResults ticker="BN" today="2026-12-07" />);
    const box = screen.getByTestId('latest-ir-results');
    expect(box.textContent).toContain('Últimos resultados');
    const links = Array.from(box.querySelectorAll('a'));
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
    expect(Array.from(screen.getByTestId('latest-ir-results').querySelectorAll('a')).map((a) => a.textContent)).toEqual(['Página del evento en IR', 'Presentación', 'Webcast', 'Grabación']);
    unmount();
    render(<LatestIrResults ticker="BN" today="2027-02-10" />);
    expect(Array.from(screen.getByTestId('latest-ir-results').querySelectorAll('a')).map((a) => a.textContent)).toEqual(['Página del evento en IR', 'Presentación', 'Webcast']);
    expect(err.mock.calls.filter((c) => String(c[0]).includes('same key'))).toEqual([]);
    err.mockRestore();
  });

  it('un evento anterior muestra grabacion y transcripcion oficiales', () => {
    render(<LatestIrResults ticker="BN" today="2026-11-11" />);
    const labels = Array.from(screen.getByTestId('latest-ir-results').querySelectorAll('a')).map((a) => a.textContent);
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

  it('la ficha lo monta en la seccion de eventos, junto al panel de eventos', () => {
    const page = readFileSync('app/(root)/research/[ticker]/page.tsx', 'utf8');
    expect(page).toMatch(/optionalSection\('eventos'[\s\S]{0,400}<CompanyEventsPanel[\s\S]{0,200}<LatestIrResults ticker=\{ticker\} today=\{[^\n]{0,120}Europe\/Madrid[^\n]{0,80}\} locale=\{locale\} \/>/);
  });

  describe('aviso de material posterior sin enlace', () => {
    const NO_POST = 'latest-ir-no-post';

    it('evento pasado con directo/presentacion pero sin grabacion ni transcripcion: aviso que no afirma "no publicado"', () => {
      render(<LatestIrResults ticker="ASTS" today="2026-12-08" />);
      const note = screen.getByTestId(NO_POST);
      expect(note.textContent).toContain('Sin enlace vigente a grabación ni transcripción');
      expect(note.textContent).toContain('no significa que no estén publicadas');
    });

    it('en ingles', () => {
      render(<LatestIrResults ticker="ASTS" today="2026-12-08" locale="en" />);
      expect(screen.getByTestId(NO_POST).textContent).toContain('does not mean they are unpublished');
    });

    it('el mismo dia del evento no se avisa (aun no se espera material posterior)', () => {
      render(<LatestIrResults ticker="ASTS" today="2026-11-09" />);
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
      expect(Array.from(screen.getByTestId('latest-ir-results').querySelectorAll('a')).map((a) => a.textContent)).toEqual(['Página del evento en IR', 'Presentación', 'Transcripción']);
      expect(screen.queryByTestId(NO_POST)).toBeNull();
    });
  });
});
