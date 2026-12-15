// @vitest-environment node
import { describe, expect, it } from 'vitest';
import { deriveFactorScores } from '@/lib/portfolio/factor-scores';

const base = {
    sharpe: 1.2,
    winRate: 0.6,
    cumulative: 0.08,
    maxDrawdown: -0.05,
    observations: 3,
    snapshots: 4,
};

describe('deriveFactorScores', () => {
    it('historial corto: bandas provisionales encogidas hacia 50, no null', () => {
        const out = deriveFactorScores(base);
        expect(out.provisional).toBe(true);
        expect(out.sessions).toBe(3);
        // Crudo consistencia: clamp(50+30)=80 -> 80*0.7+18=74; encogido 3/30.
        expect(out.quality).toBe(Math.round(50 + (74 - 50) * 0.1));
        expect(out.growth).not.toBeNull();
        expect(out.value).not.toBeNull();
    });

    it('30 sesiones: banda firme sin encoger ni etiqueta provisional', () => {
        const out = deriveFactorScores({ ...base, observations: 40, snapshots: 35 });
        expect(out.provisional).toBe(false);
        expect(out.quality).toBe(74);
        expect(out.growth).toBe(66);
        expect(out.value).toBe(90);
    });

    it('sin métrica real o sin conteo verificado: null, nunca inventado', () => {
        expect(deriveFactorScores({ ...base, sharpe: null }).quality).toBeNull();
        const noCount = deriveFactorScores({ ...base, snapshots: null });
        expect(noCount).toEqual({
            quality: null, growth: null, value: null, provisional: false, sessions: null,
        });
        expect(deriveFactorScores({ ...base, observations: 1, snapshots: 1 }).quality).toBeNull();
    });
});
