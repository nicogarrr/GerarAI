/** Mirror the API's public alias boundary for older or cached responses. */
export function communityPublicAlias(value: string | null | undefined): string | null {
  const alias = typeof value === 'string' ? value.trim() : '';
  return alias && !alias.startsWith('~') ? alias : null;
}
