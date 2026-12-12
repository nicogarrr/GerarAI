import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { ExpertRivalAssumptions, LeanSealBadge } from '@/components/research/LeanSealBadge';
import { ThesisSummary } from '@/components/research/ThesisSummary';
import { extractLeanSeal, extractRivalAssumptions } from '@/lib/research/lean-seal';

const SHA = 'a'.repeat(64);
const seal = {
    label_es: 'Aritmética y lógica verificadas, supuestos a la vista',
    label_en: 'Arithmetic and logic verified, assumptions in plain sight',
    sha256: SHA,
    verified_at: '2026-12-12T10:00:00Z',
    evidence_identity: 'ev-1',
    ticker: 'ITX.MC',
    version: 3,
};

describe('LeanSealBadge', () => {
    it('sin sello en el payload no pinta nada (comportamiento idéntico)', () => {
        const { container } = render(<LeanSealBadge thesis={{ version: 3 }} locale="es" />);
        expect(container).toBeEmptyDOMElement();
        expect(screen.queryByTestId('lean-seal')).not.toBeInTheDocument();
    });

    it('con sello: etiqueta honesta, hash corto, fecha y versión; nunca «tesis verdadera»', () => {
        render(<LeanSealBadge thesis={{ lean_seal: seal }} locale="es" />);
        const badge = screen.getByTestId('lean-seal');
        expect(badge).toHaveTextContent('Aritmética y lógica verificadas, supuestos a la vista');
        expect(badge).toHaveTextContent(`${'a'.repeat(12)}…`);
        expect(badge).toHaveTextContent('v3');
        expect(badge.querySelector('time')).toHaveAttribute('dateTime', '2026-12-12T10:00:00Z');
        expect(badge).not.toHaveTextContent(/tesis (verdadera|verificada)/i);
    });

    it('en inglés usa label_en', () => {
        render(<LeanSealBadge thesis={{ lean_seal: seal }} locale="en" />);
        expect(screen.getByTestId('lean-seal')).toHaveTextContent(
            'Arithmetic and logic verified, assumptions in plain sight',
        );
    });

    it('enlace a la prueba solo si el payload lo trae y es seguro', () => {
        const { rerender } = render(
            <LeanSealBadge thesis={{ lean_seal: { ...seal, proof_url: 'https://example.com/Tesis.lean' } }} locale="es" />,
        );
        expect(screen.getByRole('link', { name: /Ver la prueba/ })).toHaveAttribute(
            'href',
            'https://example.com/Tesis.lean',
        );
        rerender(
            <LeanSealBadge thesis={{ lean_seal: { ...seal, proof_url: 'javascript:alert(1)' } }} locale="es" />,
        );
        expect(screen.queryByRole('link')).not.toBeInTheDocument();
    });

    it('un sha256 que no es de verdad no sella nada', () => {
        expect(extractLeanSeal({ lean_seal: { ...seal, sha256: 'abc' } })).toBeNull();
        expect(extractLeanSeal(null)).toBeNull();
        expect(extractLeanSeal({ lean_seal: 'sí' })).toBeNull();
        // Contrato real backend: valuation_basis.lean_seal.
        expect(extractLeanSeal({ valuation_basis: { lean_seal: seal } })?.sha256).toBe(seal.sha256);
    });

    it('junto al resumen de la ficha; retenido si el texto está retenido', () => {
        const thesis = {
            status: 'published',
            version: 3,
            executive_summary: 'Resumen.',
            lean_seal: seal,
        };
        const { rerender } = render(<ThesisSummary thesis={thesis} model={{ publishable: true }} locale="es" />);
        expect(screen.getByTestId('lean-seal')).toBeInTheDocument();
        rerender(<ThesisSummary thesis={thesis} model={{ publishable: false }} locale="es" />);
        expect(screen.queryByTestId('lean-seal')).not.toBeInTheDocument();
    });
});

describe('ExpertRivalAssumptions (disenso visible)', () => {
    const rivals = [
        { expert: 'risk', label_es: seal.label_es, label_en: seal.label_en, sha256: SHA, compiled: true },
        { expert: 'valuation', label_es: seal.label_es, label_en: seal.label_en, sha256: null, compiled: false },
    ];

    it('sin rivales no pinta nada', () => {
        const { container } = render(<ExpertRivalAssumptions payload={{ sections: [] }} locale="es" />);
        expect(container).toBeEmptyDOMElement();
        expect(extractRivalAssumptions(undefined)).toEqual([]);
    });

    it('cada rival con su sello propio o «sin verificar» declarado, sin mezclar', () => {
        render(<ExpertRivalAssumptions payload={{ rival_assumptions: rivals }} locale="es" />);
        expect(screen.getByTestId('expert-rival-risk')).toHaveTextContent(seal.label_es);
        expect(screen.getByTestId('expert-rival-risk')).toHaveTextContent(`${'a'.repeat(12)}…`);
        expect(screen.getByTestId('expert-rival-valuation')).toHaveTextContent(/Sin verificar/);
        expect(screen.getByTestId('expert-rival-assumptions')).toHaveTextContent(/No se mezclan/);
    });

    it('compiled sin hash comprobable se declara sin verificar', () => {
        const parsed = extractRivalAssumptions({
            rival_assumptions: [{ expert: 'news', sha256: 'x', compiled: true }],
        });
        expect(parsed[0].compiled).toBe(false);
    });
});
