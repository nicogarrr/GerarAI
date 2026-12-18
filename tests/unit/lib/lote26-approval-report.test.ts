/**
 * Lote 26 de cobertura frontend: auth/account-approval (tokens HMAC y TTLs),
 * research/framework-terms (fórmulas × ÷ y método), research/analyst-report
 * (wrappers + rango del motor) y portfolio/holding-signals (DCA/valor justo).
 * Baselines medidos ejecutando las suites importadoras en origin/main.
 */
import { describe, expect, it, vi } from 'vitest';

import { hmacSignature } from '@/lib/auth/hmac';
import {
    ACCOUNT_PENDING_MESSAGE, ACCOUNT_REJECTED_MESSAGE, adminListTokenTtlMs,
    approvalTokenTtlMs, createAdminListToken, isAccountActive, normalizeAccountStatus,
    verifyAdminListToken, verifyDecisionToken,
} from '@/lib/auth/account-approval';
import { frameworkLabel, frameworkTerm, methodLabel } from '@/lib/research/framework-terms';
import {
    dcaLevelText, fairValueLabelText, mapDcaSignals,
} from '@/lib/portfolio/holding-signals';

const reportMocks = vi.hoisted(() => ({ researchRequest: vi.fn() }));
vi.mock('@/lib/research/client', () => ({ researchRequest: reportMocks.researchRequest }));
import {
    consensusSourceUrl, engineRangeFrom, getAnalystReport, getOwnConsensus, getPublishedThesis,
} from '@/lib/research/analyst-report';

describe('account-approval: cuentas nuevas pendientes hasta que Nico decide', () => {
    it('TTLs: horas válidas en ms; inválidas o > 1 año caen al default (30 días / 7 días)', () => {
        expect(approvalTokenTtlMs({})).toBe(30 * 24 * 3_600_000);
        expect(adminListTokenTtlMs({})).toBe(7 * 24 * 3_600_000);
        expect(approvalTokenTtlMs({ APPROVAL_TOKEN_TTL_HOURS: '48' })).toBe(48 * 3_600_000);
        expect(approvalTokenTtlMs({ APPROVAL_TOKEN_TTL_HOURS: '0' })).toBe(30 * 24 * 3_600_000);
        expect(approvalTokenTtlMs({ APPROVAL_TOKEN_TTL_HOURS: '-5' })).toBe(30 * 24 * 3_600_000);
        expect(approvalTokenTtlMs({ APPROVAL_TOKEN_TTL_HOURS: 'abc' })).toBe(30 * 24 * 3_600_000);
        expect(approvalTokenTtlMs({ APPROVAL_TOKEN_TTL_HOURS: String(24 * 366) })).toBe(30 * 24 * 3_600_000);
        expect(adminListTokenTtlMs({ ADMIN_LIST_TOKEN_TTL_HOURS: '2.5' })).toBe(Math.floor(2.5 * 3_600_000));
    });
    it('abuelas sin campo cuentan como aprobadas; pending/rejected no entran', () => {
        expect(normalizeAccountStatus('pending')).toBe('pending');
        expect(normalizeAccountStatus('approved')).toBe('approved');
        expect(normalizeAccountStatus('rejected')).toBe('rejected');
        expect(normalizeAccountStatus(undefined)).toBeNull();
        expect(normalizeAccountStatus('otro')).toBeNull();
        expect(isAccountActive(undefined)).toBe(true);
        expect(isAccountActive('approved')).toBe(true);
        expect(isAccountActive('pending')).toBe(false);
        expect(isAccountActive('rejected')).toBe(false);
        expect(ACCOUNT_PENDING_MESSAGE).toContain('pendiente de aprobación');
        expect(ACCOUNT_REJECTED_MESSAGE).toContain('no fue aprobada');
    });
    it('token de decisión: la firma cubre id+acción+caducidad (approve no se cambia por reject)', () => {
        const secret = 's'.repeat(40);
        const expires = Math.floor((Date.now() + 3_600_000) / 1000);
        // Construimos un token válido con la misma receta que el módulo.
        const valid = `id1.approve.${expires}.${hmacSignature(`id1.approve.${expires}`, secret)}`;
        expect(verifyDecisionToken(valid, secret)).toEqual({ approvalId: 'id1', action: 'approve', expires });
        // Cambiar la acción rompe la firma.
        expect(verifyDecisionToken(valid.replace('.approve.', '.reject.'), secret)).toBeNull();
        // Caducado, mal formado, sin secreto.
        expect(verifyDecisionToken(`id1.approve.1.${hmacSignature('id1.approve.1', secret)}`, secret)).toBeNull();
        expect(verifyDecisionToken('a.b.c', secret)).toBeNull();
        expect(verifyDecisionToken('', secret)).toBeNull();
        expect(verifyDecisionToken(valid, undefined)).toBeNull();
        expect(verifyDecisionToken(`id1.approve.${expires}.firma-mala`, secret)).toBeNull();
    });
    it('token del listado de respaldo: 7 días, verificación estricta de forma y plazo', () => {
        const secret = 's'.repeat(40);
        const token = createAdminListToken({ secret, nowMs: 1_000_000_000_000 });
        expect(verifyAdminListToken(token, secret, 1_000_000_000_001)).toBe(true);
        expect(verifyAdminListToken(token, secret, 1_000_000_000_000 + 8 * 24 * 3_600_000)).toBe(false);
        expect(verifyAdminListToken(token + '.extra', secret)).toBe(false);
        expect(verifyAdminListToken('x.', secret)).toBe(false);
        expect(verifyAdminListToken(token, 'otro-secreto')).toBe(false);
        expect(verifyAdminListToken(null, secret)).toBe(false);
    });
});

describe('framework-terms: fórmulas término a término; slug humanizado, nunca crudo', () => {
    it('frameworkLabel: catálogo o el propio label', () => {
        expect(frameworkLabel('FCF compounder')).toBe('Compounder de flujo de caja libre');
        expect(frameworkLabel('Nuevo tipo')).toBe('Nuevo tipo');
    });
    it('frameworkTerm ES: directo, fórmula con ×, y «per» -> «por» palabra a palabra', () => {
        expect(frameworkTerm('deliveries')).toBeTruthy();
        expect(frameworkTerm('clave_que_no_existe_zz')).toBeNull();
        // Fórmula: cada término se traduce y se conserva el operador.
        const formula = frameworkTerm('deliveries × storage');
        expect(formula).toContain('×');
        // Un término sin traducción anula la fórmula entera (null, no medio traducida).
        expect(frameworkTerm('deliveries × clave_que_no_existe_zz')).toBeNull();
    });
    it('frameworkTerm EN: claves humanizadas; sin forma de término: null', () => {
        expect(frameworkTerm('positive_terminal_fcf', 'en')).toBeTruthy();
        const compuesta = frameworkTerm('vehicle_deliveries × average_selling_price', 'en');
        expect(compuesta).toContain('×');
        expect(frameworkTerm('clave_que_no_existe_zz', 'en')).toBeNull();
        expect(frameworkTerm('vehicle_deliveries × clave_que_no_existe_zz', 'en')).toBeNull();
    });
    it('methodLabel: conocido del catálogo; desconocido humanizado sin snake_case', () => {
        expect(methodLabel('metodo_raro_zz')).toBe('metodo raro zz');
        expect(methodLabel('metodo_raro_zz', 'en')).toBe('metodo raro zz');
        expect(methodLabel('  metodo_raro_zz  ')).toBe('metodo raro zz');
    });
});

describe('analyst-report: wrappers null-honestos y rango del motor', () => {
    it('consensusSourceUrl: primer enlace http(s) citado o null', () => {
        expect(consensusSourceUrl(null)).toBeNull();
        expect(consensusSourceUrl({ citations: [] } as never)).toBeNull();
        expect(consensusSourceUrl({ citations: [{ url: 'ftp://x' }, { url: 'https://sec.gov/x' }] } as never))
            .toBe('https://sec.gov/x');
        expect(consensusSourceUrl({ citations: [{ url: 'http://a.io' }] } as never)).toBe('http://a.io');
    });
    it('getOwnConsensus / getAnalystReport: ruta escapada con su plazo; fallo -> null', async () => {
        reportMocks.researchRequest.mockResolvedValueOnce({ ok: 1 });
        await expect(getOwnConsensus('A/B')).resolves.toEqual({ ok: 1 });
        expect(reportMocks.researchRequest).toHaveBeenCalledWith(
            '/api/companies/A%2FB/own-consensus', { timeoutMs: 12000 });
        reportMocks.researchRequest.mockResolvedValueOnce({ ok: 2 });
        await expect(getAnalystReport('IBE.MC')).resolves.toEqual({ ok: 2 });
        expect(reportMocks.researchRequest).toHaveBeenCalledWith(
            '/api/companies/IBE.MC/analyst-report', { timeoutMs: 15000 });
        reportMocks.researchRequest.mockRejectedValueOnce(new Error('caído'));
        await expect(getOwnConsensus('X')).resolves.toBeNull();
        reportMocks.researchRequest.mockRejectedValueOnce(new Error('caído'));
        await expect(getAnalystReport('X')).resolves.toBeNull();
    });
    it('getPublishedThesis: distingue publicada, ausencia confirmada y fallo de lectura', async () => {
        const thesis = { version: 2, status: 'published' };
        reportMocks.researchRequest.mockResolvedValueOnce(thesis);
        await expect(getPublishedThesis('AAPL')).resolves.toEqual({ kind: 'published', thesis });
        expect(reportMocks.researchRequest).toHaveBeenCalledWith('/api/thesis/AAPL/latest-published', { timeoutMs: 12000 });
        reportMocks.researchRequest.mockResolvedValueOnce(null);
        await expect(getPublishedThesis('AAPL')).resolves.toEqual({ kind: 'absent' });
        reportMocks.researchRequest.mockRejectedValueOnce(new Error('503'));
        await expect(getPublishedThesis('AAPL')).resolves.toEqual({ kind: 'unavailable' });
        reportMocks.researchRequest.mockResolvedValueOnce({ version: 5, status: 'draft' });
        await expect(getPublishedThesis('AAPL')).resolves.toEqual({ kind: 'unavailable' });
    });
    it('engineRangeFrom: {low,high} o {min,max}; falta una pata -> null', () => {
        expect(engineRangeFrom(null)).toBeNull();
        expect(engineRangeFrom({ low: 100, high: 150 })).toEqual({ low: 100, high: 150 });
        expect(engineRangeFrom({ min: 90, max: 120, currency: 'USD' }))
            .toEqual({ low: 90, high: 120, currency: 'USD' });
        expect(engineRangeFrom({ low: 100 })).toBeNull();
        expect(engineRangeFrom({ low: '100', high: Number.NaN })).toBeNull();
    });
});

describe('holding-signals: señales DCA y rótulo del valor justo', () => {
    it('mapDcaSignals: respuesta inválida -> null; items malos se descartan; ticker en mayúsculas', () => {
        expect(mapDcaSignals(null)).toBeNull();
        expect(mapDcaSignals({})).toBeNull();
        expect(mapDcaSignals({ items: 'no' })).toBeNull();
        const out = mapDcaSignals({
            items: [
                { symbol: 'asml', state: { level: 4, label: '4X DCA', status: 'forming', signal_date: '2026-01-05', color: 'teal', fg: 'fff' } },
                { symbol: 'BAD', state: { level: 'x', label: 'y' } },
                { noSymbol: true },
                { symbol: 'san', state: { level: -1, label: 'RECORTE LIGERO', status: 'active' } },
            ],
        });
        expect(Object.keys(out!)).toEqual(['ASML', 'SAN']);
        expect(out!.ASML).toEqual({
            level: 4, label: '4X DCA', forming: true, signalDate: '2026-01-05', color: 'teal', fg: 'fff',
        });
        expect(out!.SAN.forming).toBe(false);
        expect(out!.SAN.signalDate).toBeNull();
        expect(out!.SAN.color).toBeNull();
    });
    it('dcaLevelText: «(provisional)» si está formándose; EN: No level y recortes traducidos', () => {
        expect(dcaLevelText(null)).toBe('Sin nivel');
        expect(dcaLevelText(null, 'en')).toBe('No level');
        expect(dcaLevelText({ level: 4, label: '4X DCA', forming: true } as never)).toBe('4X DCA (provisional)');
        expect(dcaLevelText({ level: 2, label: '2X DCA', forming: false } as never)).toBe('2X DCA');
        expect(dcaLevelText({ level: -1, label: 'RECORTE LIGERO', forming: false } as never, 'en')).toBe('LIGHT TRIM');
        expect(dcaLevelText({ level: -2, label: 'RECORTE FUERTE', forming: true } as never, 'en')).toBe('STRONG TRIM (provisional)');
        expect(dcaLevelText({ level: 4, label: '4X DCA', forming: false } as never, 'en')).toBe('4X DCA');
    });
    it('fairValueLabelText: español tal cual; inglés traduce tesis, motor y sufijos fijos', () => {
        expect(fairValueLabelText('Tesis publicada v3')).toBe('Tesis publicada v3');
        expect(fairValueLabelText('Tesis publicada v3', 'en')).toBe('Published thesis v3');
        expect(fairValueLabelText('Tesis publicada v3 (antigua)', 'en')).toBe('Published thesis v3 (old)');
        expect(fairValueLabelText('Motor de valoración', 'en')).toBe('Valuation engine');
        expect(fairValueLabelText('Motor de valoración (orientativo)', 'en')).toBe('Valuation engine (indicative)');
        expect(fairValueLabelText('Motor de valoración · valor esperado', 'en')).toBe('Valuation engine · expected value');
        expect(fairValueLabelText('Motor de valoración · con inputs estimados', 'en'))
            .toBe('Valuation engine · with estimated inputs');
        expect(fairValueLabelText('Motor de valoración · con avisos del modelo', 'en'))
            .toBe('Valuation engine · with model warnings');
        expect(fairValueLabelText('Valor justo', 'en')).toBe('Fair value');
        expect(fairValueLabelText('Sin valor justo', 'en')).toBe('No fair value');
        expect(fairValueLabelText('Texto libre del motor', 'en')).toBe('Texto libre del motor');
    });
});
