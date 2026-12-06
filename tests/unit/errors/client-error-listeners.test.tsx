// @vitest-environment jsdom
import { render } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const report = vi.hoisted(() => vi.fn());
vi.mock('@/lib/report-client-error', () => ({ reportClientError: report }));

import ClientErrorListeners from '@/components/errors/ClientErrorListeners';

beforeEach(() => report.mockReset());

describe('ClientErrorListeners', () => {
  it('error no capturado -> onerror, con el Error si viene; si no, con el mensaje', () => {
    render(<ClientErrorListeners />);
    const error = new Error('x');
    window.dispatchEvent(new ErrorEvent('error', { error, message: 'x' }));
    window.dispatchEvent(new ErrorEvent('error', { message: 'Script error.' }));
    expect(report).toHaveBeenNthCalledWith(1, error, 'onerror');
    expect(report).toHaveBeenNthCalledWith(2, 'Script error.', 'onerror');
  });
  it('promesa rechazada -> unhandledrejection con su motivo', () => {
    render(<ClientErrorListeners />);
    const event = new Event('unhandledrejection') as Event & { reason?: unknown };
    event.reason = 'motivo';
    window.dispatchEvent(event);
    expect(report).toHaveBeenCalledWith('motivo', 'unhandledrejection');
  });
  it('al desmontar quita los listeners y no pinta nada', () => {
    const { container, unmount } = render(<ClientErrorListeners />);
    expect(container).toBeEmptyDOMElement();
    unmount();
    window.dispatchEvent(new ErrorEvent('error', { message: 'tarde' }));
    expect(report).not.toHaveBeenCalled();
  });
});
