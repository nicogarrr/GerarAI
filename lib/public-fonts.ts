import localFont from "next/font/local";

// Un solo woff2 variable (pesos 200–800, `display: swap`). Lo usan la
// landing, el auth y la app autenticada: `--font-sans` apunta a
// `--font-manrope`, que define esta clase en el <html>. El mono no cambia.
export const publicSans = localFont({
  src: "../app/fonts/Manrope-Variable.woff2",
  weight: "200 800",
  display: "swap",
  preload: true,
  variable: "--font-manrope",
});
