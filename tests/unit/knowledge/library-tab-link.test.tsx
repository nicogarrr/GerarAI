import { fireEvent, render, screen } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import { KnowledgeTabLink } from '@/components/knowledge/KnowledgeTabLink';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';

it('activa un enlace de pestaña al pulsar Espacio una vez, sin interceptar Enter ni flechas', () => {
  const open = vi.fn((event: React.MouseEvent) => event.preventDefault());
  render(
    <Tabs activationMode="manual" value="biblioteca">
      <TabsList aria-label="Biblioteca">
        <TabsTrigger asChild value="biblioteca"><KnowledgeTabLink href="/knowledge">Biblioteca</KnowledgeTabLink></TabsTrigger>
        <TabsTrigger asChild value="principios"><KnowledgeTabLink href="/knowledge?tab=principios" onClick={open}>Principios</KnowledgeTabLink></TabsTrigger>
      </TabsList>
      <TabsContent value="biblioteca">Documentos</TabsContent>
    </Tabs>,
  );
  const tab = screen.getByRole('tab', { name: 'Principios' });
  expect(tab).toHaveAttribute('href', '/knowledge?tab=principios');
  expect(fireEvent.keyDown(tab, { key: 'Enter' })).toBe(true);
  expect(open).not.toHaveBeenCalled(); // Enter nativo se verifica en Chromium.
  fireEvent.keyDown(tab, { key: 'ArrowLeft' });
  expect(open).not.toHaveBeenCalled();
  expect(fireEvent.keyDown(tab, { key: ' ', repeat: true })).toBe(false);
  expect(open).not.toHaveBeenCalled();
  expect(fireEvent.keyDown(tab, { key: ' ' })).toBe(false);
  expect(open).toHaveBeenCalledOnce();
});
