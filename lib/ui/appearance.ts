/** The browser preference also lets the server paint the selected theme on first render. */
export const APPEARANCE_COOKIE = 'gerarai_theme';
export const APPEARANCES = ['dark', 'light'] as const;
export type Appearance = typeof APPEARANCES[number];

export function resolveAppearance(value: unknown): Appearance {
  return value === 'light' ? 'light' : 'dark';
}

export function persistAppearance(appearance: Appearance): boolean {
  const pair = `${APPEARANCE_COOKIE}=${appearance}`;
  try {
    document.cookie = `${pair}; path=/; max-age=31536000; samesite=lax${location.protocol === 'https:' ? '; secure' : ''}`;
    return document.cookie.split(';').some((value) => value.trim() === pair);
  } catch {
    return false;
  }
}
