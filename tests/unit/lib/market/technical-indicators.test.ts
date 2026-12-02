import { describe, expect, it } from 'vitest';
import {
    aggregateWeekly, cciSeries, emaSeries, kstSeries, macdSeries, momentumSeries,
    rsiSeries, stochasticSeries, type TechnicalBar,
} from '@/lib/market/technical';

/**
 * Valores de referencia VERIFICADOS, no calculados a mano: dataset
 * determinista (generador pseudoaleatorio con semilla 20261202, 160 barras
 * OHLCV) evaluado con dos implementaciones independientes:
 *  - transcripción directa de las fórmulas documentadas en lib/market/technical.ts;
 *  - librerías `ta` 0.11.0 (EMA/MACD/Estocástico/CCI: coincidencia exacta)
 *    y `pandas-ta` 0.4.71b0 (KST: idéntico salvo su convención de ROC ×100).
 * El RSI es el de Wilder (1978, semilla SMA); `ta` (semilla ewm) converge al
 * mismo valor con diferencia < 2e-4 en la cola, lo que confirma la fórmula.
 * Las barras se fechan en días laborables terminando el viernes 2026-11-27.
 */
const REF_BARS: ReadonlyArray<{ open: number; high: number; low: number; close: number; volume: number }> = [
    { open: 99.7728, high: 100.4419, low: 98.958, close: 99.1193, volume: 630925 },
    { open: 98.8056, high: 99.1082, low: 97.9351, close: 98.4511, volume: 449485 },
    { open: 98.0441, high: 99.4695, low: 97.4233, close: 98.9474, volume: 425557 },
    { open: 98.7945, high: 99.8903, low: 98.3738, close: 99.492, volume: 657558 },
    { open: 99.0302, high: 99.5394, low: 98.4169, close: 99.007, volume: 241892 },
    { open: 98.6197, high: 98.9945, low: 97.9115, close: 98.7769, volume: 595857 },
    { open: 98.6913, high: 100.3642, low: 98.5759, close: 100.1273, volume: 850897 },
    { open: 100.0424, high: 100.4178, low: 98.9058, close: 99.6327, volume: 391410 },
    { open: 99.5767, high: 100.8218, low: 98.8621, close: 100.5375, volume: 514726 },
    { open: 100.3056, high: 100.9395, low: 99.3233, close: 99.828, volume: 867333 },
    { open: 100.267, high: 100.7819, low: 98.7337, close: 98.9178, volume: 681206 },
    { open: 99.4243, high: 100.0054, low: 97.3641, close: 97.8867, volume: 360089 },
    { open: 97.7751, high: 97.8981, low: 97.1362, close: 97.3009, volume: 546086 },
    { open: 96.9256, high: 98.6324, low: 96.7164, close: 97.834, volume: 428184 },
    { open: 97.9665, high: 98.7526, low: 96.2033, close: 96.8032, volume: 632916 },
    { open: 96.8864, high: 97.6764, low: 95.633, close: 95.805, volume: 880281 },
    { open: 95.2839, high: 95.6874, low: 94.7377, close: 94.805, volume: 340668 },
    { open: 94.5933, high: 95.0609, low: 94.33, close: 94.8727, volume: 513168 },
    { open: 94.5459, high: 95.551, low: 94.2849, close: 95.0394, volume: 766234 },
    { open: 94.5168, high: 96.6255, low: 93.7926, close: 95.7838, volume: 127913 },
    { open: 95.6613, high: 96.2318, low: 94.9623, close: 95.3499, volume: 869904 },
    { open: 95.5888, high: 96.3331, low: 94.6663, close: 95.2086, volume: 547669 },
    { open: 95.7655, high: 96.5286, low: 93.7852, close: 94.5839, volume: 273405 },
    { open: 94.7946, high: 95.9467, low: 93.9624, close: 95.8103, volume: 749698 },
    { open: 95.8784, high: 97.1769, low: 95.7467, close: 97.104, volume: 644679 },
    { open: 97.5248, high: 97.7457, low: 95.9817, close: 96.2391, volume: 194679 },
    { open: 95.8891, high: 97.1301, low: 95.1406, close: 96.5882, volume: 228178 },
    { open: 96.5649, high: 98.1684, low: 96.0838, close: 97.8425, volume: 470304 },
    { open: 97.9787, high: 98.3029, low: 96.4344, close: 97.1722, volume: 638179 },
    { open: 97.33, high: 97.786, low: 95.6178, close: 95.9113, volume: 450044 },
    { open: 96.2789, high: 96.7722, low: 95.2853, close: 95.9125, volume: 485409 },
    { open: 95.5279, high: 96.2982, low: 94.8038, close: 95.0676, volume: 674011 },
    { open: 94.7436, high: 96.0021, low: 94.023, close: 95.3862, volume: 336879 },
    { open: 95.3519, high: 95.8856, low: 94.6595, close: 94.8818, volume: 565685 },
    { open: 94.4215, high: 96.4182, low: 93.7791, close: 95.7839, volume: 845522 },
    { open: 95.6227, high: 96.3559, low: 95.2174, close: 95.3519, volume: 763150 },
    { open: 95.3042, high: 96.116, low: 94.5253, close: 95.4129, volume: 780393 },
    { open: 95.3353, high: 96.1097, low: 94.5921, close: 94.8368, volume: 345838 },
    { open: 94.814, high: 95.4355, low: 93.3036, close: 94.1, volume: 377166 },
    { open: 93.8516, high: 94.5039, low: 93.5123, close: 93.7289, volume: 656671 },
    { open: 93.9887, high: 95.2232, low: 93.8863, close: 94.4874, volume: 397200 },
    { open: 93.9553, high: 94.3804, low: 92.8957, close: 93.3562, volume: 296158 },
    { open: 93.1209, high: 93.6993, low: 92.0599, close: 92.4483, volume: 530549 },
    { open: 91.9304, high: 92.6399, low: 90.4063, close: 91.1315, volume: 113699 },
    { open: 91.208, high: 91.8498, low: 89.626, close: 89.8791, volume: 746349 },
    { open: 90.3217, high: 90.5117, low: 88.5532, close: 88.7234, volume: 563620 },
    { open: 88.7766, high: 89.8642, low: 88.0166, close: 89.2922, volume: 893261 },
    { open: 89.4293, high: 90.0309, low: 89.0734, close: 89.2403, volume: 302796 },
    { open: 89.6171, high: 89.6956, low: 89.1521, close: 89.544, volume: 195471 },
    { open: 89.5667, high: 90.0701, low: 88.6977, close: 88.7741, volume: 603011 },
    { open: 89.0389, high: 89.5749, low: 88.2515, close: 89.3475, volume: 724103 },
    { open: 89.5657, high: 89.6571, low: 87.9113, close: 88.2826, volume: 816941 },
    { open: 88.1552, high: 89.2992, low: 87.6135, close: 89.0593, volume: 641785 },
    { open: 89.3977, high: 90.2763, low: 89.1412, close: 90.0523, volume: 514523 },
    { open: 90.4122, high: 90.8404, low: 89.1939, close: 89.5399, volume: 651726 },
    { open: 89.2209, high: 89.4293, low: 87.8924, close: 88.3394, volume: 238010 },
    { open: 87.8346, high: 88.3852, low: 87.03, close: 87.3516, volume: 265780 },
    { open: 87.7978, high: 88.0876, low: 85.8404, close: 86.3974, volume: 360044 },
    { open: 86.7775, high: 87.2178, low: 84.5986, close: 85.2115, volume: 222353 },
    { open: 85.2733, high: 85.9838, low: 84.3478, close: 84.7657, volume: 778911 },
    { open: 84.8454, high: 85.2253, low: 83.4125, close: 83.9657, volume: 469396 },
    { open: 84.0445, high: 85.1104, low: 83.6559, close: 84.4763, volume: 130310 },
    { open: 84.7499, high: 85.8195, low: 84.6231, close: 85.6576, volume: 314298 },
    { open: 85.3876, high: 87.0892, low: 85.167, close: 86.8513, volume: 324308 },
    { open: 86.5646, high: 88.3075, low: 86.2263, close: 87.8954, volume: 730517 },
    { open: 88.3541, high: 88.8357, low: 86.6234, close: 87.2842, volume: 343753 },
    { open: 86.8961, high: 89.1495, low: 86.5846, close: 88.4146, volume: 811616 },
    { open: 88.4526, high: 88.5864, low: 87.6042, close: 87.9701, volume: 611123 },
    { open: 88.2895, high: 88.6164, low: 87.81, close: 87.9057, volume: 777467 },
    { open: 87.8664, high: 88.7225, low: 87.3732, close: 88.2049, volume: 152179 },
    { open: 88.4758, high: 89.8584, low: 88.0659, close: 89.2463, volume: 354848 },
    { open: 89.0227, high: 90.1353, low: 88.796, close: 89.9367, volume: 575755 },
    { open: 90.0264, high: 91.2184, low: 89.8873, close: 90.727, volume: 743446 },
    { open: 90.5664, high: 91.7468, low: 89.8481, close: 91.3234, volume: 376307 },
    { open: 91.1585, high: 92.1351, low: 91.0944, close: 91.7656, volume: 303600 },
    { open: 91.642, high: 93.6442, low: 90.9307, close: 92.9046, volume: 111908 },
    { open: 92.6979, high: 94.1899, low: 92.4672, close: 93.9672, volume: 261514 },
    { open: 93.9603, high: 94.3145, low: 93.7694, close: 94.141, volume: 172831 },
    { open: 94.2111, high: 96.2145, low: 94.1536, close: 95.4216, volume: 488763 },
    { open: 95.2819, high: 96.4644, low: 95.0495, close: 95.7812, volume: 560757 },
    { open: 96.1661, high: 96.9942, low: 94.4361, close: 94.6007, volume: 247379 },
    { open: 94.8643, high: 95.9276, low: 94.29, close: 95.2003, volume: 402411 },
    { open: 95.7088, high: 96.1554, low: 95.2978, close: 95.3495, volume: 543917 },
    { open: 95.2509, high: 95.7424, low: 94.5251, close: 95.1758, volume: 192450 },
    { open: 95.3613, high: 96.1064, low: 95.2908, close: 95.4346, volume: 661444 },
    { open: 95.2316, high: 95.8231, low: 94.4848, close: 94.6947, volume: 723455 },
    { open: 94.5307, high: 96.3495, low: 93.7835, close: 95.5726, volume: 640656 },
    { open: 95.496, high: 95.5947, low: 94.9385, close: 95.0019, volume: 437800 },
    { open: 95.0062, high: 95.1876, low: 93.3921, close: 93.6066, volume: 183867 },
    { open: 93.8727, high: 94.1572, low: 92.1541, close: 92.9281, volume: 704753 },
    { open: 93.2821, high: 94.4693, low: 92.8959, close: 93.663, volume: 285908 },
    { open: 94.0538, high: 94.6258, low: 93.4627, close: 93.9099, volume: 630376 },
    { open: 93.9117, high: 95.2251, low: 93.6427, close: 94.6692, volume: 176654 },
    { open: 94.6812, high: 96.1539, low: 94.1494, close: 95.3086, volume: 176385 },
    { open: 95.083, high: 95.2974, low: 93.6801, close: 93.956, volume: 169845 },
    { open: 93.938, high: 94.4791, low: 92.5834, close: 92.6572, volume: 725329 },
    { open: 92.434, high: 92.5481, low: 91.5678, close: 92.1936, volume: 366415 },
    { open: 92.0232, high: 92.754, low: 91.3449, close: 91.6059, volume: 209224 },
    { open: 91.415, high: 91.8862, low: 90.2766, close: 90.7376, volume: 627051 },
    { open: 90.467, high: 92.1658, low: 90.3002, close: 91.6209, volume: 552816 },
    { open: 91.5659, high: 91.8227, low: 90.7973, close: 91.5531, volume: 107810 },
    { open: 91.3128, high: 92.8427, low: 90.8094, close: 92.118, volume: 507587 },
    { open: 91.9664, high: 92.064, low: 91.1393, close: 91.5421, volume: 343763 },
    { open: 92.0671, high: 92.1807, low: 90.5371, close: 90.9861, volume: 121509 },
    { open: 91.4598, high: 92.3398, low: 90.7122, close: 92.1542, volume: 800402 },
    { open: 91.7633, high: 93.3527, low: 91.2247, close: 92.5779, volume: 801599 },
    { open: 92.852, high: 93.2453, low: 91.2797, close: 91.45, volume: 174752 },
    { open: 90.9437, high: 92.1545, low: 90.4841, close: 91.6431, volume: 459063 },
    { open: 92.0213, high: 92.8584, low: 91.778, close: 92.0303, volume: 404088 },
    { open: 92.0462, high: 92.4109, low: 91.0702, close: 91.6507, volume: 286471 },
    { open: 91.556, high: 92.3769, low: 90.7932, close: 92.262, volume: 710311 },
    { open: 92.2898, high: 92.6126, low: 91.2228, close: 91.4209, volume: 324726 },
    { open: 91.3127, high: 92.0584, low: 89.8141, close: 90.4086, volume: 362642 },
    { open: 90.3792, high: 91.7696, low: 89.6449, close: 91.0622, volume: 185052 },
    { open: 90.9876, high: 91.8182, low: 90.2105, close: 91.511, volume: 208839 },
    { open: 91.7166, high: 92.2171, low: 90.3141, close: 90.5516, volume: 698631 },
    { open: 90.4024, high: 90.8672, low: 90.1947, close: 90.5947, volume: 855498 },
    { open: 90.0563, high: 90.8904, low: 89.6147, close: 90.4905, volume: 422797 },
    { open: 90.1041, high: 91.8554, low: 89.4756, close: 91.6453, volume: 400911 },
    { open: 91.8179, high: 92.1408, low: 91.3471, close: 91.576, volume: 739136 },
    { open: 92.038, high: 93.1551, low: 91.5574, close: 92.8093, volume: 285012 },
    { open: 93.0098, high: 93.8062, low: 92.4259, close: 93.1315, volume: 136304 },
    { open: 92.9912, high: 94.5529, low: 92.3207, close: 93.8991, volume: 473404 },
    { open: 94.179, high: 95.3233, low: 93.5186, close: 94.9412, volume: 362142 },
    { open: 95.3873, high: 96.1274, low: 93.8746, close: 94.6674, volume: 116805 },
    { open: 94.4115, high: 94.8488, low: 92.8755, close: 93.4956, volume: 555905 },
    { open: 93.377, high: 93.9692, low: 93.1972, close: 93.9107, volume: 234002 },
    { open: 94.3875, high: 95.1014, low: 93.3758, close: 93.9125, volume: 205040 },
    { open: 93.4024, high: 93.8918, low: 92.574, close: 93.3084, volume: 821307 },
    { open: 93.5759, high: 95.0109, low: 93.3539, close: 94.6924, volume: 247614 },
    { open: 94.2159, high: 95.0171, low: 93.5565, close: 94.0199, volume: 291334 },
    { open: 93.6605, high: 94.2655, low: 92.8579, close: 93.1443, volume: 741308 },
    { open: 92.9585, high: 93.8087, low: 92.6301, close: 93.1654, volume: 222967 },
    { open: 92.9418, high: 94.7956, low: 92.8154, close: 94.1497, volume: 837963 },
    { open: 94.2189, high: 96.1371, low: 94.14, close: 95.3854, volume: 833937 },
    { open: 95.4099, high: 96.2202, low: 94.4146, close: 94.7997, volume: 877666 },
    { open: 94.2997, high: 95.0093, low: 93.295, close: 93.9459, volume: 492717 },
    { open: 93.496, high: 95.0181, low: 93.4223, close: 94.6867, volume: 764536 },
    { open: 94.1908, high: 96.1756, low: 93.8404, close: 96.0335, volume: 480331 },
    { open: 96.2029, high: 97.5497, low: 95.6281, close: 96.8546, volume: 579614 },
    { open: 96.5063, high: 97.1307, low: 95.8538, close: 96.1291, volume: 716196 },
    { open: 95.7576, high: 96.3426, low: 95.5674, close: 95.7964, volume: 646900 },
    { open: 95.6082, high: 96.0114, low: 95.0178, close: 95.3742, volume: 650018 },
    { open: 95.2273, high: 95.6405, low: 94.5003, close: 95.0785, volume: 552998 },
    { open: 95.352, high: 95.8833, low: 93.6287, close: 94.2474, volume: 650281 },
    { open: 94.1722, high: 94.3557, low: 92.5008, close: 92.9421, volume: 735164 },
    { open: 93.3511, high: 94.0597, low: 91.0762, close: 91.7302, volume: 833541 },
    { open: 91.9414, high: 92.4367, low: 90.3712, close: 90.8195, volume: 679037 },
    { open: 90.6476, high: 91.4523, low: 89.9045, close: 91.1351, volume: 483249 },
    { open: 91.4379, high: 91.6426, low: 90.1515, close: 90.5698, volume: 878102 },
    { open: 90.0812, high: 91.5266, low: 89.36, close: 91.2607, volume: 710941 },
    { open: 90.9194, high: 91.3874, low: 90.3766, close: 90.9402, volume: 229973 },
    { open: 90.5989, high: 91.2484, low: 89.4361, close: 90.2283, volume: 835462 },
    { open: 89.7804, high: 90.6794, low: 89.2366, close: 90.2667, volume: 107111 },
    { open: 90.2409, high: 90.7146, low: 89.1787, close: 89.3341, volume: 615600 },
    { open: 89.4886, high: 90.1985, low: 88.9584, close: 89.115, volume: 630115 },
    { open: 88.9034, high: 89.6136, low: 88.0073, close: 88.7497, volume: 705455 },
    { open: 89.2568, high: 89.8576, low: 87.1608, close: 87.6689, volume: 218139 },
    { open: 87.4296, high: 88.5578, low: 87.0361, close: 88.497, volume: 366575 },
    { open: 88.761, high: 89.32, low: 87.5418, close: 87.6896, volume: 188788 },
];

function withDates(): TechnicalBar[] {
    const bars: TechnicalBar[] = [];
    const day = new Date('2026-11-27T00:00:00Z');
    for (let i = REF_BARS.length - 1; i >= 0; i--) {
        while (day.getUTCDay() === 0 || day.getUTCDay() === 6) day.setUTCDate(day.getUTCDate() - 1);
        bars.unshift({ date: day.toISOString().slice(0, 10), ...REF_BARS[i] });
        day.setUTCDate(day.getUTCDate() - 1);
    }
    return bars;
}

const BARS = withDates();
const CLOSES = BARS.map((bar) => bar.close);

describe('indicadores técnicos: valores de referencia', () => {
    it('EMA 12/26 sembrada en el primer valor', () => {
        const ema12 = emaSeries(CLOSES, 12);
        const ema26 = emaSeries(CLOSES, 26);
        expect(ema12[0]).toBe(CLOSES[0]);
        expect(ema12[159]).toBeCloseTo(89.611517, 6);
        expect(ema12[158]).toBeCloseTo(89.960957, 6);
        expect(ema26[159]).toBeCloseTo(91.100744, 6);
    });

    it('MACD 12/26/9: línea, señal e histograma coherentes', () => {
        const { macd, signal, histogram } = macdSeries(CLOSES);
        expect(macd[0]).toBe(0);
        expect(macd[1]).toBeCloseTo(-0.053304, 6);
        expect(signal[1]).toBeCloseTo(-0.010661, 6);
        expect(macd[159]).toBeCloseTo(-1.489227, 6);
        expect(macd[158]).toBeCloseTo(-1.412679, 6);
        expect(signal[159]).toBeCloseTo(-1.091212, 6);
        expect(histogram[159]).toBeCloseTo(macd[159] - signal[159], 12);
    });

    it('RSI 14 de Wilder: null antes de 14, semilla SMA en 14, suavizado después', () => {
        const rsi = rsiSeries(CLOSES);
        expect(rsi.slice(0, 14).every((value) => value === null)).toBe(true);
        expect(rsi[14]).toBeCloseTo(38.389894, 6);
        expect(rsi[30]).toBeCloseTo(44.407581, 6);
        expect(rsi[159]).toBeCloseTo(30.197595, 6);
        expect(rsi[158]).toBeCloseTo(33.019735, 6);
    });

    it('Estocástico rápido 14/3: null antes de tiempo y valores de referencia', () => {
        const { k, d } = stochasticSeries(BARS);
        expect(k.slice(0, 13).every((value) => value === null)).toBe(true);
        expect(d.slice(0, 15).every((value) => value === null)).toBe(true);
        expect(k[13]).toBeCloseTo(26.463972, 6);
        expect(d[15]).toBeCloseTo(14.123851, 6);
        expect(k[159]).toBeCloseTo(9.304345, 6);
        expect(d[159]).toBeCloseTo(11.696084, 6);
    });

    it('Momentum 10: null las 10 primeras barras', () => {
        const momentum = momentumSeries(CLOSES);
        expect(momentum.slice(0, 10).every((value) => value === null)).toBe(true);
        expect(momentum[10]).toBeCloseTo(-0.2015, 6);
        expect(momentum[159]).toBeCloseTo(-2.8802, 6);
        expect(momentum[158]).toBeCloseTo(-2.6381, 6);
    });

    it('KST corto: primer valor en la barra 44, señal en la 52, cola de referencia', () => {
        const { kst, signal } = kstSeries(CLOSES);
        expect(kst.slice(0, 44).every((value) => value === null)).toBe(true);
        expect(kst[44]).toBeCloseTo(-33.572192, 6);
        expect(signal.slice(0, 52).every((value) => value === null)).toBe(true);
        expect(signal[52]).toBeCloseTo(-51.151047, 6);
        expect(kst[159]).toBeCloseTo(-45.298782, 6);
        expect(kst[158]).toBeCloseTo(-40.945594, 6);
        expect(signal[159]).toBeCloseTo(-24.763541, 6);
    });

    it('CCI 20: null antes de 20 y valores de referencia', () => {
        const cci = cciSeries(BARS);
        expect(cci.slice(0, 19).every((value) => value === null)).toBe(true);
        expect(cci[19]).toBeCloseTo(-115.647931, 6);
        expect(cci[159]).toBeCloseTo(-98.952979, 6);
        expect(cci[158]).toBeCloseTo(-107.647365, 6);
    });
});

describe('indicadores técnicos: bordes sin inventar datos', () => {
    it('series vacías o cortas devuelven null/vacío, nunca NaN ni 0', () => {
        expect(macdSeries([])).toEqual({ macd: [], signal: [], histogram: [] });
        expect(emaSeries([], 12)).toEqual([]);
        expect(rsiSeries(CLOSES.slice(0, 14)).every((value) => value === null)).toBe(true);
        expect(stochasticSeries(BARS.slice(0, 13).map((bar) => ({ ...bar }))).k.every((value) => value === null)).toBe(true);
        expect(kstSeries(CLOSES.slice(0, 44)).kst.every((value) => value === null)).toBe(true);
        expect(cciSeries(BARS.slice(0, 19)).every((value) => value === null)).toBe(true);
        for (const value of [...rsiSeries(CLOSES), ...momentumSeries(CLOSES), ...cciSeries(BARS)]) {
            expect(value === null || Number.isFinite(value)).toBe(true);
        }
    });

    it('una barra sin OHLC apaga solo las ventanas que la contienen, nunca las anteriores', () => {
        const broken = BARS.map((bar, i) => (i === 100 ? { ...bar, high: null } : bar));
        const sto = stochasticSeries(broken);
        const cci = cciSeries(broken);
        const stoOk = stochasticSeries(BARS);
        const cciOk = cciSeries(BARS);
        for (let i = 0; i < BARS.length; i++) {
            const inKWindow = i >= 100 && i < 100 + 14;
            const inCciWindow = i >= 100 && i < 100 + 20;
            if (inKWindow) expect(sto.k[i]).toBeNull(); else expect(sto.k[i]).toBe(stoOk.k[i]);
            if (inCciWindow) expect(cci[i]).toBeNull(); else expect(cci[i]).toBe(cciOk[i]);
        }
    });

    it('añadir una barra sin OHLC al final no cambia ningún valor pasado (sin repintado)', () => {
        const last = BARS[BARS.length - 1];
        const extended = [...BARS, { ...last, date: '2099-01-01', high: null, low: null }];
        expect(stochasticSeries(extended).k.slice(0, BARS.length)).toEqual(stochasticSeries(BARS).k);
        expect(stochasticSeries(extended).d.slice(0, BARS.length)).toEqual(stochasticSeries(BARS).d);
        expect(cciSeries(extended).slice(0, BARS.length)).toEqual(cciSeries(BARS));
        expect(stochasticSeries(extended).k[BARS.length]).toBeNull();
        expect(cciSeries(extended)[BARS.length]).toBeNull();
    });

    it('rango plano (máximo = mínimo) fija %K en 50, no en NaN', () => {
        const flat: TechnicalBar[] = Array.from({ length: 20 }, (_, i) => ({
            date: `2026-01-${String(i + 1).padStart(2, '0')}`, open: 10, high: 10, low: 10, close: 10, volume: 1,
        }));
        const { k } = stochasticSeries(flat);
        expect(k[13]).toBe(50);
        expect(cciSeries(flat)[19]).toBe(0);
        expect(rsiSeries(flat.map((bar) => bar.close))[14]).toBe(50);
    });

    it('RSI 100 solo con ganancias reales y pérdidas 0 (serie plana da 50)', () => {
        const rising = Array.from({ length: 20 }, (_, i) => 10 + i);
        expect(rsiSeries(rising)[14]).toBe(100);
        expect(rsiSeries(rising)[19]).toBe(100);
    });

    it('un cierre a 0 no produce Infinity ni NaN en el ROC del KST', () => {
        const closes = Array.from({ length: 60 }, (_, i) => (i === 25 ? 0 : 10 + i / 10));
        const { kst, signal } = kstSeries(closes);
        for (const value of [...kst, ...signal]) {
            if (value !== null) expect(Number.isFinite(value)).toBe(true);
        }
    });
});

describe('aggregateWeekly: barras semanales ISO desde las diarias', () => {
    const DAILY: TechnicalBar[] = [
        { date: '2026-11-23', open: 10, high: 12, low: 9, close: 11, volume: 100 },   // lunes
        { date: '2026-11-25', open: 11, high: 13, low: 10, close: 12, volume: 200 },  // miércoles
        { date: '2026-11-27', open: 12, high: 14, low: 11, close: 13, volume: null }, // viernes
        { date: '2026-11-30', open: 13, high: 15, low: 12, close: 14, volume: 50 },   // lunes siguiente
        { date: '2027-01-01', open: 14, high: 16, low: 13, close: 15, volume: 60 },   // viernes de otra semana (año nuevo)
    ];

    it('agrupa por semana ISO con fecha de la última sesión y extremos reales', () => {
        const weekly = aggregateWeekly(DAILY);
        expect(weekly).toHaveLength(3);
        expect(weekly[0]).toEqual({ date: '2026-11-27', open: 10, high: 14, low: 9, close: 13, volume: 300 });
        expect(weekly[1]).toEqual({ date: '2026-11-30', open: 13, high: 15, low: 12, close: 14, volume: 50 });
        expect(weekly[2]).toEqual({ date: '2027-01-01', open: 14, high: 16, low: 13, close: 15, volume: 60 });
    });

    it('volumen null solo si ninguna sesión lo trae; OHLC null si ninguna lo trae', () => {
        const weekly = aggregateWeekly([
            { date: '2026-11-23', open: null, high: null, low: null, close: 11, volume: null },
            { date: '2026-11-24', open: null, high: null, low: null, close: 12, volume: null },
        ]);
        expect(weekly).toHaveLength(1);
        expect(weekly[0]).toEqual({ date: '2026-11-24', open: null, high: null, low: null, close: 12, volume: null });
    });

    it('la entrada desordenada no cambia el resultado', () => {
        const shuffled = [DAILY[2], DAILY[4], DAILY[0], DAILY[3], DAILY[1]];
        expect(aggregateWeekly(shuffled)).toEqual(aggregateWeekly(DAILY));
    });

    it('agregar las barras de referencia da una semana por cada 5 sesiones laborables', () => {
        const weekly = aggregateWeekly(BARS);
        expect(weekly.length).toBe(Math.ceil(BARS.length / 5));
        expect(weekly[weekly.length - 1].date).toBe('2026-11-27');
        expect(weekly[weekly.length - 1].close).toBe(CLOSES[159]);
        for (const bar of weekly) expect(bar.close).toBeGreaterThan(0);
    });
});
