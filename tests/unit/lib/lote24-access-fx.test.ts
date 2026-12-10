/**
 * Lote 24 de cobertura frontend: access-request (reglas puras del formulario
 * cerrado), tracked-analysis-status y analyst-target-currency. Baselines
 * medidos ejecutando las suites importadoras en origin/main.
 */
import { describe, expect, it } from 'vitest';

import {
    ACCESS_REQUEST_LIMITS, buildNotification, notifyTarget, parseAccessRequest, smtpConfig,
} from '@/lib/access-request';
import { analysisStatusLabel } from '@/lib/tracked-analysis-status';
import {
    convertWithPortfolioFx, sameTargetUnit, unconvertedTargetLabel,
} from '@/lib/analyst-target-currency';

describe('access-request: el registro esta cerrado; la trampa se responde como si fuera bien', () => {
    it('limites documentados del formulario y anti-abuso por IP', () => {
        expect(ACCESS_REQUEST_LIMITS).toEqual({
            nameMax: 120, noteMax: 500, emailMax: 254, perIpPerHour: 5, windowMs: 3_600_000,
        });
    });
    it('honeypot relleno: spam, sin guardar (pero sin delatar la trampa)', () => {
        expect(parseAccessRequest({ name: 'Bot', email: 'b@x.io', note: '', honeypot: 'relleno' }))
            .toEqual({ ok: false, reason: 'spam' });
    });
    it('validacion con motivo estable: nombre, email y nota', () => {
        expect(parseAccessRequest({ name: ' ', email: 'a@b.io', note: '' }))
            .toMatchObject({ ok: false, reason: 'invalid', field: 'name', code: 'nameMissing' });
        expect(parseAccessRequest({ name: 'A', email: 'a@b.io', note: '' }))
            .toMatchObject({ ok: false, field: 'name', code: 'nameMissing' });
        expect(parseAccessRequest({ name: 'x'.repeat(121), email: 'a@b.io', note: '' }))
            .toMatchObject({ ok: false, field: 'name', code: 'nameTooLong' });
        expect(parseAccessRequest({ name: 'Ana', email: 'no-es-email', note: '' }))
            .toMatchObject({ ok: false, field: 'email', code: 'emailInvalid' });
        expect(parseAccessRequest({ name: 'Ana', email: 'a@b.io', note: 'n'.repeat(501) }))
            .toMatchObject({ ok: false, field: 'note', code: 'noteTooLong' });
        expect(parseAccessRequest(null)).toMatchObject({ ok: false, field: 'name' });
    });
    it('normaliza: espacios colapsados, email en minusculas', () => {
        const out = parseAccessRequest({ name: '  Ana   Maria  ', email: ' ANA@X.IO ', note: '  hola ' });
        expect(out).toEqual({ ok: true, value: { name: 'Ana Maria', email: 'ana@x.io', note: 'hola' } });
    });
    it('notifyTarget: solo un destino valido; smtpConfig: null sin credenciales, defaults Gmail', () => {
        expect(notifyTarget({})).toBeNull();
        expect(notifyTarget({ ACCESS_REQUEST_NOTIFY_EMAIL: 'no-email' })).toBeNull();
        expect(notifyTarget({ ACCESS_REQUEST_NOTIFY_EMAIL: ' admin@x.io ' })).toBe('admin@x.io');
        expect(smtpConfig({})).toBeNull();
        expect(smtpConfig({ SMTP_USER: 'u' })).toBeNull();
        // La contrasena de aplicacion llega con espacios; se compactan.
        expect(smtpConfig({ SMTP_USER: 'u@x.io', SMTP_PASS: 'abcd efgh ijkl' })).toEqual({
            host: 'smtp.gmail.com', port: 465, user: 'u@x.io', pass: 'abcdefghijkl', from: 'u@x.io',
        });
        expect(smtpConfig({ SMTP_USER: 'u', SMTP_PASS: 'p', SMTP_HOST: 'smtp.o.io', SMTP_PORT: '587', MAIL_FROM: 'f@x.io' }))
            .toEqual({ host: 'smtp.o.io', port: 587, user: 'u', pass: 'p', from: 'f@x.io' });
        expect(smtpConfig({ SMTP_USER: 'u', SMTP_PASS: 'p', SMTP_PORT: '99999' })?.port).toBe(465);
    });
    it('buildNotification: nada del visitante va sin acotar (saltos fuera, 200 chars)', () => {
        const { subject, text } = buildNotification(
            { name: 'Inyeccion\r\nBcc: x@y.z ' + 'n'.repeat(300), email: 'e@x.io', note: '' }, 42);
        expect(subject).not.toContain('\n');
        expect(subject).toMatch(/^GerarAI: nueva solicitud de acceso \(/);
        expect(text).toContain('Email: e@x.io');
        expect(text).toContain('Nota: (sin nota)');
        expect(text).toContain('Solicitudes guardadas en total: 42.');
        expect(text).toContain('nadie entra hasta que tu lo abras');
        expect(text.length).toBeLessThan(1500);
    });
    it('el tope es de 200 caracteres POR CAMPO (un nombre de 300 queda en 200)', () => {
        const name = 'A' + 'n'.repeat(299);
        const { subject, text } = buildNotification({ name, email: 'e@x.io', note: 'nota' }, 1);
        // Pin exacto del .slice(0, 200): sin el tope, el nombre entraria entero.
        const cleaned = name.slice(0, 200);
        expect(subject).toBe(`GerarAI: nueva solicitud de acceso (${cleaned})`);
        expect(text).toContain(`Nombre: ${cleaned}`);
        expect(text).not.toContain(name);
        // La nota NO se acota aqui (clean solo se aplica al nombre):
        // pin del contrato actual por si el alcance del saneado cambia.
        const nota = 'x'.repeat(300);
        const { text: text2 } = buildNotification({ name: 'Ana', email: 'e@x.io', note: nota }, 1);
        expect(text2).toContain(nota);
    });
});

describe('tracked-analysis-status: veredicto en palabras, nunca snake_case crudo', () => {
    it('estados: en curso, reintento, fallo, completado, no disponible', () => {
        expect(analysisStatusLabel(null)).toBeNull();
        for (const status of ['queued', 'running', 'retrying']) {
            expect(analysisStatusLabel({ status, as_of: 'x' })).toBe('Analizando');
        }
        expect(analysisStatusLabel({ status: 'dispatch_failed', as_of: 'x' })).toBe('Análisis pendiente de reintento');
        expect(analysisStatusLabel({ status: 'failed', as_of: 'x' })).toBe('No se pudo completar el análisis');
        expect(analysisStatusLabel({ status: 'succeeded', as_of: 'x' })).toBe('Análisis completado');
        expect(analysisStatusLabel({ status: 'que', as_of: 'x' })).toBe('Estado de análisis no disponible');
    });
    it('quema de caja es veredicto, no hueco; insufficient_data lleva el motivo en palabras', () => {
        expect(analysisStatusLabel({ status: 'succeeded', as_of: 'x', thesis_status: 'quema_de_caja' }))
            .toBe('Sin valoración: quema de caja');
        expect(analysisStatusLabel({ status: 'succeeded', as_of: 'x', thesis_status: 'insufficient_data' }))
            .toBe('Análisis: faltan datos');
        expect(analysisStatusLabel({
            status: 'succeeded', as_of: 'x', thesis_status: 'insufficient_data',
            missing_inputs: ['shares_diluted'],
        })).toBe('Análisis: faltan datos (acciones en circulación)');
        expect(analysisStatusLabel({
            status: 'succeeded', as_of: 'x', thesis_status: 'insufficient_data',
            missing_inputs: ['revenue_history_two_periods', 'normalized_fcf_margin'],
        })).toBe('Análisis: faltan datos (ingresos de dos ejercicios y margen FCF)');
        // Clave desconocida: «supuestos del modelo», nunca la clave cruda.
        expect(analysisStatusLabel({
            status: 'succeeded', as_of: 'x', thesis_status: 'insufficient_data',
            missing_inputs: ['clave_nueva_del_backend'],
        })).toBe('Análisis: faltan datos (supuestos del modelo)');
        expect(analysisStatusLabel({
            status: 'succeeded', as_of: 'x', thesis_status: 'insufficient_data',
            missing_inputs: ['revenue_history_two_periods', 'normalized_fcf_margin', 'shares_diluted', 'fiscal_year'],
        })).toBe('Análisis: faltan datos (ingresos de dos ejercicios y margen FCF y 2 más)');
        // Duplicados se deduplican.
        expect(analysisStatusLabel({
            status: 'succeeded', as_of: 'x', thesis_status: 'insufficient_data',
            missing_inputs: ['fiscal_year', 'fiscal_year'],
        })).toBe('Análisis: faltan datos (cierre de ejercicio)');
    });
});

describe('analyst-target-currency: nunca un objetivo en USD junto a un precio en EUR sin decirlo', () => {
    const rates = [
        { currency: 'USD', rate: 1.08, scope: 'positions' },
        { currency: 'USD', rate: 1.05 },
        { currency: 'GBP', rate: 0.85, scope: 'positions' },
    ];
    it('GBp != GBP: peniques a libras exactos (÷100) sin tipo de cambio', () => {
        expect(convertWithPortfolioFx(250, 'GBp', 'GBP', null, null)).toBe(2.5);
        expect(convertWithPortfolioFx(2.5, 'GBP', 'GBp', null, null)).toBe(250);
        expect(sameTargetUnit('GBp', 'GBP')).toBe(false);
        expect(sameTargetUnit('GBp', 'GBX')).toBe(true);
        expect(sameTargetUnit('EUR', 'EUR')).toBe(true);
        expect(sameTargetUnit('EUR', null)).toBe(false);
    });
    it('misma divisa: pasa tal cual; sin tipos de cartera: null (se etiquetara ADR)', () => {
        expect(convertWithPortfolioFx(10, 'EUR', 'EUR', null, 'EUR')).toBe(10);
        expect(convertWithPortfolioFx(10, 'USD', 'EUR', null, null)).toBeNull();
        expect(convertWithPortfolioFx(Number.NaN, 'USD', 'EUR', rates, 'EUR')).toBeNull();
        expect(convertWithPortfolioFx(10, 'XXX-INVALID', 'EUR', rates, 'EUR')).toBeNull();
    });
    it('convierte via divisa base prefiriendo el tipo de posiciones', () => {
        // Tipo «divisa base por 1 unidad»: 100 USD * 1.08 EUR/USD / 1 EUR = 108.
        expect(convertWithPortfolioFx(100, 'USD', 'EUR', rates, 'EUR')).toBeCloseTo(108, 9);
        // Prefiere scope positions (1.08) sobre el generico (1.05).
        const solo = [{ currency: 'USD', rate: 1.05 }];
        expect(convertWithPortfolioFx(100, 'USD', 'EUR', solo, 'EUR')).toBeCloseTo(105, 9);
        // Falta un tipo: null.
        expect(convertWithPortfolioFx(100, 'USD', 'JPY', rates, 'EUR')).toBeNull();
        expect(convertWithPortfolioFx(100, 'USD', 'EUR', [{ currency: 'USD', rate: -1 }], 'EUR')).toBeNull();
    });
    it('etiqueta del objetivo sin convertir: ADR solo para USD', () => {
        expect(unconvertedTargetLabel('usd')).toBe('(ADR, USD)');
        expect(unconvertedTargetLabel('gbp')).toBe('(en GBP)');
    });
});
