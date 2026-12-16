import { beforeEach, expect, it, vi } from 'vitest';
import { uploadCommunityThesis, updateCommunityThesisVisibility } from '@/lib/actions/community-theses.actions';
import { createThesisCollection, deleteThesisCollection } from '@/lib/actions/thesis-social.actions';
import { editThesisComment } from '@/lib/actions/thesis-community.actions';
import { createThesisShareLink } from '@/lib/actions/thesis-share.actions';
import { setKnowledgeDocumentVisibility } from '@/lib/actions/research-tools.actions';
import { validateThesisFile } from '@/lib/research/community-thesis-input';

const h = vi.hoisted(() => ({ request: vi.fn(), revalidate: vi.fn(), locale: 'en' }));
vi.mock('next/cache', () => ({ revalidatePath: h.revalidate }));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: async () => ({ id: 'fixture', username: 'test' }) }));
vi.mock('@/lib/i18n/server', () => ({ getLocale: async () => h.locale }));
vi.mock('@/lib/research/client', () => ({ researchRequest: h.request, jsonBody: JSON.stringify }));

beforeEach(() => {
  vi.clearAllMocks();
  h.locale = 'en';
});

it('localizes a rejected thesis and preserves the price parser used by the library', async () => {
  const form = new FormData();
  expect(await uploadCommunityThesis(form)).toEqual({ ok: false, message: 'Choose your thesis file.' });
  form.set('file', new File(['sample'], 'example.pdf'));
  form.set('title', 'ACME');
  form.set('visibility', 'paid');
  form.set('price_eur', '12,3456');
  const message = 'Use at most two decimal places, for example 9.50.';
  expect(await uploadCommunityThesis(form)).toEqual({ ok: false, message });
  expect(await updateCommunityThesisVisibility(1, form)).toEqual({ ok: false, message });
  await expect(setKnowledgeDocumentVisibility(1, form)).rejects.toMatchObject({ field: 'price_eur', message });
  expect(h.request).not.toHaveBeenCalled();
  expect(h.revalidate).not.toHaveBeenCalled();
});

it('formats the document size according to the request, not the process', () => {
  const file = { name: 'sample.txt', size: 5.5 * 1024 * 1024 };
  expect(validateThesisFile(file, undefined, 'en')).toMatchObject({ ok: false, error: expect.stringContaining('5.5 MB') });
  expect(validateThesisFile(file)).toMatchObject({ ok: false, error: expect.stringContaining('5,5 MB') });
});

it.each(['A%41PL', 'ß', 'ſAN', 'ıBM'])('never uploads a thesis under a different ticker (%s)', async (ticker) => {
  const form = new FormData();
  form.set('file', new File(['sample'], 'example.pdf'));
  form.set('title', 'ACME');
  form.set('ticker', ticker);
  expect(await uploadCommunityThesis(form)).toMatchObject({ ok: false, message: expect.stringContaining('ticker') });
  expect(await createThesisShareLink(ticker)).toEqual({ ok: false, message: 'The stock symbol is invalid.' });
  expect(h.request).not.toHaveBeenCalled();
  expect(h.revalidate).not.toHaveBeenCalled();
});

it('keeps actionable 422 errors localized and isolated between requests', async () => {
  expect(await createThesisCollection('  ', '', 'private')).toMatchObject({
    ok: false, status: 422, message: 'The text is empty.',
  });
  expect(await deleteThesisCollection(0)).toMatchObject({
    ok: false, status: 422, message: 'The identifier is invalid.',
  });
  expect(await editThesisComment('AAPL', 'x'.repeat(281))).toMatchObject({
    ok: false, status: 422, message: 'Maximum 280 characters.',
  });
  h.locale = 'es';
  expect(await editThesisComment('AAPL', 'x'.repeat(281))).toMatchObject({
    ok: false, status: 422, message: 'Máximo 280 caracteres.',
  });
  expect(h.request).not.toHaveBeenCalled();
});
