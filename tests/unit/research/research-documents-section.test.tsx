import { fireEvent, render, screen } from '@testing-library/react';
import { prerender } from 'react-dom/static';
import { describe, expect, it, vi } from 'vitest';
const refresh = vi.hoisted(() => vi.fn());
vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh }) }));
import { ResearchRetryButton } from '@/components/research/sections/ResearchRetryButton';
import { ResearchDocumentsSection } from '@/components/research/sections/ResearchDocumentsSection';

describe('Research documents on the Sources tab', () => {
  it('keeps sibling sources visible and renders a retry button for the failed documents read', async () => {
    const build = vi.fn(async () => { throw new Error('documents read failed'); });
    const { prelude } = await prerender(<>
      <p>Independent company filings</p>
      <ResearchDocumentsSection build={build} locale="en" title="Documents" />
    </>);
    const html = await new Response(prelude).text();
    expect(build).toHaveBeenCalledOnce();
    expect(html).toContain('Independent company filings');
    expect(html).toContain('<button');
    expect(html).toContain('Retry');
    expect(html).not.toContain('documents read failed');
  });

  it('renders verified documents when the read succeeds', async () => {
    const { prelude } = await prerender(<ResearchDocumentsSection build={async () => <p>Annual report</p>} locale="en" title="Documents" />);
    const html = await new Response(prelude).text();
    expect(html).toContain('Annual report');
    expect(html).not.toContain('Retry');
  });
});


it('refreshes the route after clicking Retry while already at the documents hash', () => {
  window.history.replaceState(null, '', '/research/BRK.B?view=fuentes#documentos');
  render(<ResearchRetryButton label="Retry" className="" />);
  fireEvent.click(screen.getByRole('button', { name: 'Retry' }));
  expect(refresh).toHaveBeenCalledOnce();
  expect(window.location.hash).toBe('#documentos');
});
