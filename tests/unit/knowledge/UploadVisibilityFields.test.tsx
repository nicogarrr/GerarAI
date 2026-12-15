import { fireEvent, render, screen } from '@testing-library/react';
import { expect, it, vi } from 'vitest';

import { UploadVisibilityFields } from '@/components/knowledge/ShareThesisForm';

vi.mock('@/lib/actions/research-tools.actions', () => ({ setKnowledgeDocumentVisibility: vi.fn() }));

it('sube en privado por defecto y pide confirmación explícita al elegir Comunidad', () => {
  render(<form aria-label="Subida de prueba"><UploadVisibilityFields /></form>);
  const form = screen.getByRole<HTMLFormElement>('form');
  const visibility = screen.getByRole('combobox');
  expect(new FormData(form).get('visibility')).toBe('tenant_private');
  expect(screen.queryByRole('checkbox')).not.toBeInTheDocument();
  expect(form.checkValidity()).toBe(true);

  fireEvent.change(visibility, { target: { value: 'community' } });
  const consent = screen.getByRole('checkbox');
  expect(consent).toBeRequired();
  expect(consent).not.toBeChecked();
  expect(new FormData(form).get('share_confirm')).toBeNull();
  expect(form.checkValidity()).toBe(false);
  fireEvent.click(consent);
  expect(new FormData(form).get('visibility')).toBe('community');
  expect(new FormData(form).get('share_confirm')).toBe('1');
  expect(form.checkValidity()).toBe(true);

  fireEvent.change(visibility, { target: { value: 'tenant_private' } });
  expect(new FormData(form).get('visibility')).toBe('tenant_private');
  expect(new FormData(form).get('share_confirm')).toBeNull();
});
