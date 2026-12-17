import { fireEvent, render, screen, within } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';

import { CommunityTheses } from '@/components/research/CommunityTheses';
import { createFormatters } from '@/lib/format';

const { feed, upload, update, version } = vi.hoisted(() => ({
  feed: vi.fn(), upload: vi.fn(), update: vi.fn(), version: vi.fn(),
}));

vi.mock('@/lib/actions/community-comment-review.actions', () => ({ reportUploadedComment: vi.fn() }));
vi.mock('@/components/forms/FileUploadInputLazy', async () => ({
  FileUploadInputLazy: (await import('@/components/forms/FileUploadInput')).FileUploadInput,
}));
vi.mock('@/lib/i18n/server', () => ({
  getT: async () => (key: string) => key,
  getFormat: async () => createFormatters('es'),
}));
vi.mock('@/lib/actions/community-theses.actions', () => ({
  getCommunityTheses: feed,
  getCommunityNotifications: async () => null,
  uploadCommunityThesis: upload,
  updateCommunityThesisVisibility: update,
  uploadCommunityThesisVersion: version,
}));

const privateThesis = { id: 8, version: 3, title: 'Tesis A', visibility: 'private', mine: true, can_read_full: true };
const paidThesis = { ...privateThesis, id: 12, title: 'Tesis B', visibility: 'paid', price_cents: 950 };

beforeEach(() => {
  vi.clearAllMocks();
  feed.mockResolvedValue({ items: [privateThesis, paidThesis], total: 2, offset: 0, hasMore: false, nextOffset: null });
});

it.each([privateThesis, paidThesis])('el botón de $title activa solo el archivo de su versión', async ({ id, title }) => {
  render(await CommunityTheses({}));
  const card = document.getElementById(`community-thesis-${id}`)!;
  const input = card.querySelector<HTMLInputElement>('input[type=file]')!;
  const clicked = vi.fn();
  input.addEventListener('click', clicked);
  fireEvent.click(within(card).getByText('Elegir archivo'));
  expect(clicked).toHaveBeenCalledOnce();
  expect(input.name).toBe('file');
  expect(input).toHaveAccessibleName(new RegExp(title));
  expect(input.form).toContainElement(within(card).getByText('Elegir archivo'));
  expect(upload).not.toHaveBeenCalled();
  expect(version).not.toHaveBeenCalled();
});

it('las tres zonas de subida tienen identificadores y ayuda locales, sin etiquetas anidadas', async () => {
  render(await CommunityTheses({}));
  const inputs = [...document.querySelectorAll<HTMLInputElement>('input[type=file]')];
  expect(inputs).toHaveLength(3);
  expect(new Set(inputs.map((input) => input.id)).size).toBe(3);
  expect(document.querySelector('label label')).toBeNull();
  for (const input of inputs) {
    expect(input.form).toContainElement(document.getElementById(input.getAttribute('aria-describedby')!));
  }
});

it('el alta conserva el modo privado sin precio ni confirmación y no hereda un archivo de gestión', async () => {
  render(await CommunityTheses({}));
  const create = screen.getByTestId('community-theses-upload-details');
  expect(create.querySelector('[name="visibility"]')).toHaveValue('private');
  expect(create.querySelector('[name="price_eur"]')).toBeNull();
  expect(create.querySelector('[name="share_confirm"]')).toBeNull();
  const card = document.getElementById('community-thesis-12')!;
  const clicked = vi.fn();
  create.querySelector('input[type=file]')!.addEventListener('click', clicked);
  fireEvent.click(within(card).getByText('Elegir archivo'));
  expect(clicked).not.toHaveBeenCalled();
});
