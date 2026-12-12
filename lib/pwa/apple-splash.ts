/**
 * Pantallas de arranque (splash) de la PWA instalada en iOS/iPadOS.
 *
 * Safari solo usa la imagen cuyo `media` coincide EXACTAMENTE con el
 * dispositivo (ancho/alto CSS + ratio); sin coincidencia muestra fondo
 * vacío al abrir desde la pantalla de inicio. Cada entrada apunta a un PNG
 * real en public/assets/splash/ (fondo #0a0a0b = theme_color, icono
 * centrado) generado a ese tamaño exacto; el test de manifest verifica
 * fichero y dimensiones para que ninguna entrada quede huérfana.
 */
export interface AppleSplashImage {
    url: string;
    media: string;
    width: number;
    height: number;
}

function splash(width: number, height: number, ratio: number): AppleSplashImage {
    return {
        url: `/assets/splash/apple-splash-${width}x${height}.png`,
        media:
            `(device-width: ${width / ratio}px) and (device-height: ${height / ratio}px) ` +
            `and (-webkit-device-pixel-ratio: ${ratio}) and (orientation: portrait)`,
        width,
        height,
    };
}

export const APPLE_SPLASH_IMAGES: AppleSplashImage[] = [
    splash(1290, 2796, 3), // iPhone 14/15/16 Pro Max
    splash(1179, 2556, 3), // iPhone 14/15/16 Pro
    splash(1170, 2532, 3), // iPhone 12/13/14
    splash(1125, 2436, 3), // iPhone X/XS/11 Pro
    splash(1242, 2688, 3), // iPhone XS Max/11 Pro Max
    splash(828, 1792, 2), // iPhone XR/11
    splash(750, 1334, 2), // iPhone SE/8
    splash(2048, 2732, 2), // iPad Pro 12,9"
    splash(1668, 2388, 2), // iPad Pro 11"
    splash(1536, 2048, 2), // iPad/iPad mini
];
