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

    it('sin métrica real o sin ningún conteo verificado: null, nunca inventado', () => {
        expect(deriveFactorScores({ ...base, sharpe: null }).quality).toBeNull();
        const noCount = deriveFactorScores({ ...base, snapshots: null, observations: null });
        expect(noCount).toEqual({
            quality: null, growth: null, value: null, provisional: false, sessions: null,
        });
        expect(deriveFactorScores({ ...base, observations: 1, snapshots: 1 }).quality).toBeNull();
    });

    it('un solo conteo verificado: bandas parciales etiquetadas provisionales, no vacío', () => {
        const out = deriveFactorScores({ ...base, snapshots: null });
        expect(out.sessions).toBe(3);
        expect(out.provisional).toBe(true);
        expect(out.quality).not.toBeNull();
        expect(out.growth).not.toBeNull();
        expect(out.value).not.toBeNull();
        // Aunque el conteo conocido supere el mínimo, el ausente no está
        // verificado: sigue provisional y encogido según el conocido.
        const long = deriveFactorScores({ ...base, observations: 40, snapshots: null });
        expect(long.provisional).toBe(true);
        expect(long.quality).toBe(74);
    });
});

describe('deriveFactorScores: métricas fuera de rango no saturan la banda', () => {
    it('winRate en % (60) se descarta como componente, no premia con 100', () => {
        const out = deriveFactorScores({ ...base, winRate: 60, observations: 40, snapshots: 40 });
        // Solo Sharpe: clamp(50 + 1,2*25) = 80.
        expect(out.quality).toBe(80);
    });
    it('caída máxima con signo positivo no es resiliencia 100: banda ausente', () => {
        const out = deriveFactorScores({ ...base, maxDrawdown: 0.05, observations: 40, snapshots: 40 });
        expect(out.value).toBeNull();
        expect(deriveFactorScores({ ...base, maxDrawdown: -1.5 }).value).toBeNull();
    });
});
