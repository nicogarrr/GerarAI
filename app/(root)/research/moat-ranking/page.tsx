import { permanentRedirect } from 'next/navigation';

/**
 * A18: Fosos es una pestaña del Screener, así que su URL canónica es
 * /screener/fosos (antes /research/moat-ranking: la barra decía Screener y
 * la URL/migas decían Research). Esta ruta queda solo como redirect
 * permanente para marcadores y enlaces viejos.
 */
export default function MoatRankingLegacyPage() {
  permanentRedirect('/screener/fosos');
}
