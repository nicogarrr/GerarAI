import localFont from "next/font/local";

// QA-07 (auditoría maestra 2026-12-15): la cursiva real del titular de la
// landing. Módulo separado de `public-fonts-editorial.ts` y solo lo
// importa la landing: el resto de páginas públicas y la vista de tesis no
// la precargan. Sin este módulo el titular caía en cursiva sintética del
// navegador y el guard de fuentes leía un fichero inexistente.
export const publicEditorialItalic = localFont({
  src: "../app/fonts/InstrumentSerif-Italic.woff2",
  variable: "--font-editorial-italic",
  weight: "400",
  style: "italic",
  display: "optional",
  preload: true,
  adjustFontFallback: "Times New Roman",
});
