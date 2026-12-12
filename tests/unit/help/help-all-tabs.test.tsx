import {fireEvent, render, screen} from '@testing-library/react';
import {beforeEach, describe, expect, it, vi} from 'vitest';
const support=vi.hoisted(()=>({email:'personal@example.invalid', displayEmail:'help@example.invalid'}));
vi.mock('@/lib/config/brand',()=>({get SUPPORT_EMAIL(){return support.email;}, get SUPPORT_EMAIL_DISPLAY(){return support.displayEmail;}}));
import HelpTabs from '@/components/help/HelpTabs';
import {LocaleProvider} from '@/lib/i18n/client';

const activate=(name:string)=>fireEvent.mouseDown(screen.getByRole('tab',{name}),{button:0,ctrlKey:false});
beforeEach(()=>{support.email='personal@example.invalid'; support.displayEmail='help@example.invalid';});
describe('HelpTabs: todos los paneles usan el locale',()=>{
 it.each(['es','en'] as const)('documentación y contacto en %s',(locale)=>{
  const en=locale==='en';
  render(<LocaleProvider locale={locale}><HelpTabs/></LocaleProvider>);
  expect(screen.getByRole('tablist',{name:en?'Help sections':'Secciones de la ayuda'})).toBeInTheDocument();
  activate(en?'Documentation':'Documentación');
  expect(screen.getByRole('heading',{name:en?'First steps: thesis → valuation → decision':'Primeros pasos: tesis → valoración → decisión'})).toBeInTheDocument();
  expect(screen.getByRole('link',{name:en?'Portfolio':'Cartera'})).toHaveAttribute('href','/portfolio');
  expect(screen.getByRole('link',{name:'/export'})).toHaveAttribute('href','/export');
  // Auditoría 375px (30-nov-2026, prod): este enlace de prosa medía 144,44x19 px.
  expect(screen.getByRole('link',{name:en?'Methodology and sources':'Metodología y fuentes'})).toHaveClass('inline-flex','min-h-11','items-center');
  expect(screen.getByText(en?'3. Decision.':'3. Decisión.')).toBeInTheDocument();
  expect(screen.getByText(en?'Glossary and methodology':'Glosario y metodología')).toBeInTheDocument();
  expect(screen.queryByRole('heading',{name:en?'Primeros pasos: tesis → valoración → decisión':'First steps: thesis → valuation → decision'})).not.toBeInTheDocument();
  activate(en?'Contact':'Contacto');
  expect(screen.getByText(en?'Questions or suggestions? Email us.':'¿Tienes preguntas o sugerencias? Escríbenos por email.')).toBeInTheDocument();
  expect(screen.getByRole('link',{name:new RegExp('help@example.invalid')})).toHaveAttribute('href','mailto:help@example.invalid');
 });
 it.each(['es','en'] as const)('sin dirección de contacto en %s',(locale)=>{
  // El correo personal interno (SUPPORT_EMAIL) existe pero NO se muestra:
  // Ayuda solo usa la dirección de soporte pública (SUPPORT_EMAIL_DISPLAY).
  support.displayEmail='';
  render(<LocaleProvider locale={locale}><HelpTabs/></LocaleProvider>);
  activate(locale==='en'?'Contact':'Contacto');
  expect(screen.getByText(locale==='en'?'Questions or suggestions? There is no published contact channel yet. Note down the page and what you expected to see, so you can write in when one opens.':'¿Tienes preguntas o sugerencias? De momento no hay un canal de contacto publicado. Anota la página y lo que esperabas ver para escribir cuando se publique.')).toBeInTheDocument();
  expect(screen.queryByRole('link',{name:/Send an email to|Enviar email a/})).not.toBeInTheDocument();
  expect(screen.queryByText(/personal@example.invalid/)).not.toBeInTheDocument();
 });
});
