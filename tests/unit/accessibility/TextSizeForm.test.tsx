import { render, screen } from '@testing-library/react';
import { expect, it, vi } from 'vitest';

import TextSizeForm from '@/components/settings/TextSizeForm';
import settings from '@/lib/i18n/messages/es/settings.json';

vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh: vi.fn() }) }));
vi.mock('@/lib/actions/text-size.actions', () => ({ updateTextSize: vi.fn() }));

it('muestra las cuatro etiquetas del diccionario y marca el tamaño guardado', () => {
  render(<TextSizeForm initial="muy-grande" />);
  const labels = settings.textSize.options;
  expect(screen.getAllByRole('button').map((button) => button.textContent?.trim())).toEqual([
    labels.pequena, labels.normal, labels.grande, labels['muy-grande'],
  ]);
  expect(screen.getByRole('button', { name: labels['muy-grande'] })).toHaveAttribute('aria-pressed', 'true');
});
