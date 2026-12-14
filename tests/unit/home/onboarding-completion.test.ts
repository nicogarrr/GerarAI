import { describe, expect, it } from 'vitest';

import { serverOnboardingComplete } from '@/lib/home/onboarding-completion';

describe('serverOnboardingComplete', () => {
  it('cuenta completa con watchlist, tesis y posición, sin depender del navegador', () => {
    expect(serverOnboardingComplete({
      watchlistCount: 2, holdingCount: 3, alertCount: 0, thesisCount: 1,
    })).toBe(true);
    expect(serverOnboardingComplete({
      watchlistCount: 5, holdingCount: 0, alertCount: 2, thesisCount: 4,
    })).toBe(true);
  });

  it('posición o alerta más otra señal de uso ya no es onboarding, falte el paso que falte', () => {
    // Sin tesis guardada pero con cartera y watchlist: falso onboarding.
    expect(serverOnboardingComplete({
      watchlistCount: 2, holdingCount: 3, alertCount: 1, thesisCount: 0,
    })).toBe(true);
    // Watchlist corta pero con cartera y tesis.
    expect(serverOnboardingComplete({
      watchlistCount: 1, holdingCount: 3, alertCount: 1, thesisCount: 1,
    })).toBe(true);
    // Una lectura fallida en otra área no resucita la tarjeta si la
    // evidencia positiva ya prueba el uso (tesis ilegible por presupuesto).
    expect(serverOnboardingComplete({
      watchlistCount: 2, holdingCount: 3, alertCount: 1, thesisCount: null,
    })).toBe(true);
    expect(serverOnboardingComplete({
      watchlistCount: null, holdingCount: 3, alertCount: 1, thesisCount: 1,
    })).toBe(true);
  });

  it('sin posición ni alerta, o con solo esa señal, el alta sigue abierta', () => {
    expect(serverOnboardingComplete({
      watchlistCount: 2, holdingCount: 0, alertCount: 0, thesisCount: 1,
    })).toBe(false);
    expect(serverOnboardingComplete({
      watchlistCount: 0, holdingCount: 1, alertCount: 0, thesisCount: 0,
    })).toBe(false);
    expect(serverOnboardingComplete({
      watchlistCount: 1, holdingCount: 0, alertCount: 1, thesisCount: 0,
    })).toBe(false);
  });

  it('sin evidencia positiva no se afirma el alta', () => {
    expect(serverOnboardingComplete({
      watchlistCount: null, holdingCount: null, alertCount: null, thesisCount: null,
    })).toBe(false);
    expect(serverOnboardingComplete({
      watchlistCount: 2, holdingCount: null, alertCount: null, thesisCount: 1,
    })).toBe(false);
  });
});
