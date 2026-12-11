import { describe, it, expect } from 'vitest';
import { isBrokenCompanyName, displayCompanyName } from '@/lib/research/company-name';

describe('company-name', () => {
  it('detects file/URL fragments as broken names', () => {
    // A12-vivo: «CSL default.aspx.» llegó a pintarse como título de posición.
    for (const broken of ['CSL default.aspx.', 'default.aspx', 'index.html', 'https://example.com/foo', 'ACME\\file', 'www.acme.com', '', '   ']) {
      expect(isBrokenCompanyName(broken)).toBe(true);
    }
    expect(isBrokenCompanyName(null)).toBe(true);
    expect(isBrokenCompanyName(undefined)).toBe(true);
  });

  it('keeps real company names, including legal .com names', () => {
    for (const ok of ['NVIDIA Corporation', 'Amazon.com, Inc.', 'Procter & Gamble', 'LVMH Moët Hennessy Louis Vuitton']) {
      expect(isBrokenCompanyName(ok)).toBe(false);
    }
  });

  it('falls back to the symbol for broken names', () => {
    expect(displayCompanyName('CSL default.aspx.', 'CSL')).toBe('CSL');
    expect(displayCompanyName('NVIDIA Corporation', 'NVDA')).toBe('NVIDIA Corporation');
    expect(displayCompanyName(null, 'ASTS')).toBe('ASTS');
  });
});
