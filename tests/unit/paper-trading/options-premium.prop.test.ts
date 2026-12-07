/**
 * Propiedad fast-check (#6780): la prima se mueve por contrato (x100), no por accion.
 *
 * El bug: la prima de una opcion se trataba como importe por contrato; el
 * efectivo movia la prima por accion sin el multiplicador estandar OCC de
 * 100 acciones. Comprar 1 contrato a prima 2,50 movia 2,50 en vez de 250.
 *
 * Propiedades sobre lib/paper-trading/options (reglas puras, sin BD):
 * 1. premiumTotal(p, c) = p redondeada a 4 decimales x 100 x c. En
 *    particular premiumTotal(p, 1) es ~p*100 (NUNCA p): la prima por accion
 *    no puede salir como total del contrato.
 * 2. Linealidad: premiumTotal(p, c) = c x premiumTotal(p, 1).
 * 3. optionCashDelta: compra = -(prima total + fee), venta = +(prima total
 *    - fee), redondeado a centimos. El fee nunca multiplica.
 * 4. buildOptionFill (compra para abrir): si hay cash suficiente devuelve un
 *    fill con la prima y contratos pedidos; si no, lo rechaza. El criterio
 *    es el coste CON multiplicador.
 *
 * Mutante que la rompe: quitar el multiplicador de premiumTotal (el bug
 * original) -> cae 1 al instante.
 */
import { describe, expect, it } from 'vitest';
import fc from 'fast-check';

import {
    STANDARD_MULTIPLIER,
    buildOptionFill,
    optionCashDelta,
    premiumTotal,
} from '@/lib/paper-trading/options';

// Prima por accion realista: ticks de 0,01/0,05, hasta 4 decimales.
const premiumArb = fc.oneof(
    fc.constantFrom(0.01, 0.05, 1, 2.5, 10, 99.99, 250),
    fc.integer({ min: 1, max: 5_000_000 }).map((mils) => mils / 10_000),
);
const contractsArb = fc.integer({ min: 1, max: 100 });
const feeArb = fc.integer({ min: 0, max: 10_000 }).map((cents) => cents / 100);

const contractArb = fc.record({
    underlying: fc.constantFrom('NVDA', 'AAPL', 'XYZ'),
    callPut: fc.constantFrom('call' as const, 'put' as const),
    strike: fc.integer({ min: 1, max: 10_000 }),
    expiry: fc.constant('2099-01-16'),
    deliverable: fc.constant('acciones' as const),
    adjusted: fc.constant(false as const),
    multiplier: fc.constant(STANDARD_MULTIPLIER),
});

describe('premiumTotal (propiedad #6780)', () => {
    it('un contrato mueve la prima x el multiplicador, nunca la prima a secas', () => {
        fc.assert(
            fc.property(premiumArb, contractsArb, (premium, contracts) => {
                const total = premiumTotal(premium, contracts);
                const rounded = Math.round(premium * 10_000) / 10_000;
                expect(total).toBeCloseTo(rounded * STANDARD_MULTIPLIER * contracts, 6);
                // Nucleo del bug: el total de 1 contrato no puede ser la prima por accion.
                if (rounded > 0) {
                    expect(premiumTotal(premium, 1)).toBeGreaterThanOrEqual(rounded * 100 - 1e-9);
                }
            }),
        );
    });

    it('es lineal en el numero de contratos', () => {
        fc.assert(
            fc.property(premiumArb, contractsArb, (premium, contracts) => {
                expect(premiumTotal(premium, contracts)).toBeCloseTo(premiumTotal(premium, 1) * contracts, 6);
            }),
        );
    });

    it('optionCashDelta mueve prima total con fee SIN multiplicar', () => {
        fc.assert(
            fc.property(premiumArb, contractsArb, feeArb, (premium, contracts, fee) => {
                const instrument = {
                    kind: 'opcion' as const,
                    contract: {
                        underlying: 'NVDA', callPut: 'call' as const, strike: 100,
                        expiry: '2099-01-16', deliverable: 'acciones' as const,
                        adjusted: false, multiplier: STANDARD_MULTIPLIER,
                    },
                    name: '',
                };
                const total = premiumTotal(premium, contracts);
                const buy = optionCashDelta({ side: 'buy', price: premium, quantity: contracts, fee, instrument });
                expect(buy).toBeCloseTo(-(total + fee), 2);
                const sell = optionCashDelta({ side: 'sell', price: premium, quantity: contracts, fee, instrument });
                expect(sell).toBeCloseTo(total - fee, 2);
            }),
        );
    });

    it('buildOptionFill compra solo si el coste CON multiplicador cabe en el cash', () => {
        fc.assert(
            fc.property(contractArb, premiumArb, contractsArb, feeArb, fc.integer({ min: 0, max: 20_000_000 }).map((c) => c / 100), (contract, premium, contracts, fee, cash) => {
                const result = buildOptionFill({
                    contract,
                    side: 'buy',
                    openClose: 'open',
                    contracts,
                    premium,
                    currency: 'USD',
                    fee,
                    executedAt: Date.UTC(2098, 0, 1),
                    clientOrderId: 'prop-6780',
                    heldContracts: 0,
                    availableCash: cash,
                });
                const cost = premiumTotal(premium, contracts, contract.multiplier) + fee;
                if (cost <= cash + 1e-9) {
                    expect(result.ok).toBe(true);
                    if (result.ok) {
                        expect(result.value.quantity).toBe(contracts);
                        expect(result.value.price).toBe(premium);
                    }
                } else {
                    expect(result.ok).toBe(false);
                }
            }),
        );
    });
});

describe('buildOptionFill en el borde exacto del cash (auditor 6, #6780)', () => {
    // Oraculo INDEPENDIENTE: aritmetica directa prima x 100 x contratos +
    // fee, sin llamar a premiumTotal ni a optionCashDelta del modulo.
    const contract = {
        underlying: 'NVDA', callPut: 'call' as const, strike: 100,
        expiry: '2099-01-16', deliverable: 'acciones' as const,
        adjusted: false, multiplier: STANDARD_MULTIPLIER,
    };
    const order = (premium: number, contracts: number, fee: number, cash: number) =>
        buildOptionFill({
            contract, side: 'buy', openClose: 'open', contracts, premium,
            currency: 'USD', fee, executedAt: Date.UTC(2098, 0, 1),
            clientOrderId: 'edge-6780', heldContracts: 0, availableCash: cash,
        });

    it('cash == coste exacto: la compra sale', () => {
        const cost = 2.5 * 100 * 1 + 0; // 250,00
        const result = order(2.5, 1, 0, cost);
        expect(result.ok).toBe(true);
    });

    it('cash = coste - 0,01: la compra se rechaza', () => {
        const cost = 2.5 * 100 * 1 + 0;
        const result = order(2.5, 1, 0, cost - 0.01);
        expect(result.ok).toBe(false);
    });

    it('el borde incluye la comision: coste con fee, cash justo y un centimo menos', () => {
        const cost = 1.05 * 100 * 3 + 2.75; // 317,75
        expect(order(1.05, 3, 2.75, cost).ok).toBe(true);
        expect(order(1.05, 3, 2.75, cost - 0.01).ok).toBe(false);
    });
});
