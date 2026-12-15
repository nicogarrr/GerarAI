'use client';

import dynamic from 'next/dynamic';

// A19 rendimiento: la ficha carga en su JS de primera carga los
// componentes cliente de TODAS sus vistas aunque solo se pinte una.
// Estos cuatro solo existen en las vistas Tesis/Chat (audio de la
// tesis, menu de exportacion con el dropdown de Radix, PDF de la
// transcripcion y el formulario de pregunta al Cerebro), asi que
// salen del entry de la ruta tras esta frontera cliente, igual que
// FileUploadInputLazy: dynamic() dentro del componente de servidor
// no saca el chunk del bundle inicial. Sin fallback visible: son
// acciones secundarias bajo el pliegue de su vista y el hueco se
// rellena al cargar el chunk sin mover el contenido principal.
// Medido en prod 2026-12-12 (main-8bfdce40): ficha 185,2 KB gzip de
// primera carga, chunk mayor 38,8 KB con dropdown+glosario.
export const ThesisAudioPlayer = dynamic(
  () => import('@/components/research/ThesisAudioPlayer'),
);
export const ThesisExportMenu = dynamic(
  () => import('@/components/research/ThesisExportMenu'),
);
export const TranscriptPdfButton = dynamic(
  () => import('@/components/research/TranscriptPdfButton'),
);
export const BrainAskForm = dynamic(
  () => import('@/components/research/BrainAskForm'),
);
// Frente E (2026-12-14): tres cliente mas que solo existen en una vista
// (ChangesFeed + ThesisWatchPanel en Cambios, ThesisApproveButton en
// Tesis) y viajaban en el JS inicial de cualquier ficha: ~38 KB de
// fuente entre los tres. Mismo criterio: sin fallback visible.
export const ChangesFeed = dynamic(
  () => import('@/components/research/ChangesFeed').then((m) => m.ChangesFeed),
);
export const ThesisWatchPanel = dynamic(
  () => import('@/components/research/ThesisWatchPanel').then((m) => m.ThesisWatchPanel),
);
export const ThesisApproveButton = dynamic(
  () => import('@/components/research/ThesisApproveButton'),
);
// CT-01 (auditoria maestra 2026-12-15): el social de tesis y el boton de
// compartir enlace solo vivian en /research/[ticker]/tesis, que en
// produccion redirige a la ficha: inalcanzables. Se montan en la seccion
// Tesis de la ficha, tras la misma frontera lazy que el resto de la vista.
export const ThesisCommunityCard = dynamic(
  () => import('@/components/research/ThesisCommunityCard').then((m) => m.ThesisCommunityCard),
);
export const ThesisSocialPanel = dynamic(
  () => import('@/components/research/ThesisSocialPanel').then((m) => m.ThesisSocialPanel),
);
export const ThesisShareButton = dynamic(
  () => import('@/components/research/ThesisShareButton'),
);
