import localFont from "next/font/local";

// Cursiva real de Instrument Serif (peso 400, woff2). El TTF se queda para
// los PDF. Solo la usa el destacado del titular de la landing: si viviera
// en `publicEditorial`, metodologia, ayuda y la tesis precargarian ~28 KB
// que no pintan. Mismo juego de glifos que la Regular (377): un recorte
// latino ahorra ~8 KB y se quedaria corto si el destacado cambia de palabra.
// `display: optional` + preload: o entra en el primer pintado o no mueve el titulo.
export const publicEditorialItalic = localFont({
  src: "../app/fonts/InstrumentSerif-Italic.woff2",
  variable: "--font-editorial-italic",
  weight: "400",
  style: "italic",
  display: "optional",
  preload: true,
  adjustFontFallback: "Times New Roman",
});
