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

  it('sin tesis, sin watchlist suficiente o sin posición/alerta no está completa', () => {
    expect(serverOnboardingComplete({
      watchlistCount: 2, holdingCount: 3, alertCount: 1, thesisCount: 0,
    })).toBe(false);
    expect(serverOnboardingComplete({
      watchlistCount: 1, holdingCount: 3, alertCount: 1, thesisCount: 1,
    })).toBe(false);
    expect(serverOnboardingComplete({
      watchlistCount: 2, holdingCount: 0, alertCount: 0, thesisCount: 1,
    })).toBe(false);
  });

  it('una lectura sin resolver o fallida no afirma el alta', () => {
    expect(serverOnboardingComplete({
      watchlistCount: null, holdingCount: 3, alertCount: 1, thesisCount: 1,
    })).toBe(false);
    expect(serverOnboardingComplete({
      watchlistCount: 2, holdingCount: 3, alertCount: 1, thesisCount: null,
    })).toBe(false);
  });
});
