"""Triaje de alertas visibles: severidad que discrimina y dedup real.

Auditoría 2026-12-14 19:02 CET: 4.953 alertas abiertas, 491 «críticas»,
la mayoría sin titular verificable. La severidad guardada nace de reglas
muy distintas (materialidad de revisión, nivel DCA/valoración, regla del
usuario) y no es comparable entre sí; pintarlas tal cual convierte
«crítica» en ruido y el badge en un número increíble.

Este módulo es la proyección de LECTURA (no reescribe filas ni reglas del
usuario):

- «critical» solo si es accionable HOY: estado abierto/reconocido (o
  snooze caducado), disparo reciente (<=14 días), titular concreto,
  fuente verificable (URL de la fuente u observación con fuente y fecha)
  y fecha del hecho. Sin esa evidencia baja a high/medium según lo que
  conste; nunca se inventa la fuente que falta.
- Las oportunidades y resúmenes (DCA, valoración, screener, digest…)
  nunca son «critical» ni «high»: una oportunidad de compra no invalida
  una tesis ni alimenta el badge. Como mucho «medium» (salvo regla
  explícita del usuario). Auditoría posterior: 4.660 abiertas y badge
  «99+» porque el nivel 4 de DCA/valoración bajaba solo a «high».
- Plausibilidad de valoración: un valor justo fuera de la banda
  0,2x-5x el precio (la del motor, ver valuation_level_provider) no es
  una oportunidad excepcional, es una cifra a revisar: como mucho
  «low» y marcada ``implausible``. Las alertas antiguas de extremos
  (+2.606 % y similares) ya no encabezan la lista.
- «high» también exige titular concreto y fuente declarada; un título
  plantilla («Revisión necesaria: …») no es titular del hecho. El
  clickbait promocional tampoco crea crítica/alta aunque traiga URL y
  no haya evento enlazado que descartar por ajeno.
- Decaimiento por edad: accionable solo <=14 días; abierta sin
  re-disparo >30 días => como mucho low; >90 días => info. Sigue
  abierta y agrupada, no se borra ni se resuelve por el sistema.
- Máximo una «critical» y tres accionables (critical+high) por
  empresa; el resto baja a medium. Una lista de trabajo, no un volcado.
- Dirección manda sobre materialidad (auditoría 2026-12-15: una
  desestimación favorable a UNH salía «Crítica»): «critical» es riesgo
  adverso que exige revisar hoy, no «noticia importante». Noticia
  positiva material como mucho «high» (se lee, no alarma); neutra o
  mixta nunca «critical» (neutra como mucho «medium», mixta «high»
  hasta confirmar el lado adverso); y una resolución favorable que
  cierra el riesgo (demanda desestimada, cargos retirados,
  investigación cerrada sin cargos) como mucho «medium»: ya no hay
  nada que defender hoy. Sin dirección declarada manda el titular
  solo para esa resolución favorable inequívoca.
- Sin dirección declarada, el titular inequívoco también capa: un
  hecho positivo material (resultados por encima de lo previsto, subida
  de previsiones o del dividendo, mejora de recomendación, recompra)
  como mucho «high»; uno neutro (en línea con lo previsto, previsiones
  sin cambios) como mucho «medium»; positivo y adverso en el mismo
  titular es mixto («high» hasta confirmar el lado adverso). Solo
  adverso no capa. Auditoría 2026-12-15: 70 crítica/alta con noticias
  positivas o neutras pintadas como «Crítica» porque el productor no
  declaró dirección y la materialidad heredaba la severidad guardada.
- Una noticia genérica de mercado («stock market today», «stocks to
  watch», cierre de índices) o lifestyle/suceso sin hecho material de
  la empresa nunca es critical/high aunque traiga titular y URL
  (auditoría 2026-12-15: genéricas «críticas» inflaban la campana,
  que cambió de 40 a 59 sin hechos nuevos que lo explicaran).
- Un hecho rutinario de empresa (seminario/webinar/congreso, campaña
  antifraude, nombramiento, lanzamiento de producto, premio o
  patrocinio) tampoco es critical/high: es información, no una
  urgencia que exija revisar hoy la tesis (auditoría 2026-12-15:
  seminarios antifraude, nombramientos y lanzamientos pintados como
  «crítica» entre 70 crítica/alta). Solo deja de ser rutinario si el
  mismo titular trae el hecho grave (dimisión/despido, investigación
  o acusación contra la empresa, retraso/cancelación/retirada del
  lanzamiento, resultados, fusión, quiebra…).
- Género editorial (auditoría 2026-12-16, alertas 4,5/10): opinión o
  lista nunca es crítica/alta —como mucho «low»— y un rumor sin
  confirmar como mucho «high», aunque traigan titular, URL y dirección
  negativa declarada: la materialidad por keywords del productor
  (earnings+dividend+contract) no es evidencia de un hecho. Solo lo
  corrobora una fuente primaria enlazada (``event_form`` de filing);
  sin ella, «crítica» exige hecho material, no un veredicto editorial.
- La identidad de empresa para dedup y para el cupo accionable ignora
  el sufijo de bolsa (SAN y SAN.MC son la misma empresa): dos copias
  del mismo hecho con distinto sufijo contaban dos veces en la
  campana y ocupaban dos huecos de la lista.
- Estado automático que se repite (nivel DCA/valoración/entry de una
  empresa, entradas de un screener guardado): cada transición o periodo
  creaba un hecho abierto nuevo y el anterior nunca se cerraba, así que
  el contador era el historial acumulado (2.216 abiertos con solo 67
  crítica/alta en el re-test del 2026-12-18), no el estado actual. Esos
  avisos se pliegan por identidad de estado y manda el representante
  más reciente, con ``grouped_count`` declarando las copias; una regla
  del usuario (precio/tesis) nunca se pliega así: cada cruce es un hecho.
- Ruido informativo caducado: un aviso automático ya en baja/info con
  30+ días desde su disparo (la misma política que la poda segura del
  backlog) deja de contar como abierto en campana, bandeja y resumen,
  declarado aparte como caducado y visible en el historial hasta
  archivarlo. Nunca crítica/alta efectiva, nunca precio/tesis ni una
  regla del usuario, y reconocerlo lo saca de esta vía.
- Periódicos, recordatorios y estado del sistema (re-test 2026-12-18,
  2.211 eventos): el digest de hoy sustituye al de ayer, el recordatorio
  de resultados de una empresa es un estado y un watchdog (cola, fuente,
  conexión) describe el estado actual, no un hecho de inversión por
  repetición. Se pliegan por identidad de estado y manda el más
  reciente; el estado del sistema nunca es crítica/alta de la bandeja
  de inversión (su superficie es el estado del servicio), como mucho
  «medium» visible en el historial.
- Ruido editorial heredado (opinión/lista, genérica de mercado o
  promocional sin filing que lo corrobore): el productor ya no crea
  esos avisos (tracked_news/regla de noticias los descartan y la
  revisión les capa la materialidad), pero las filas antiguas seguían
  contando como abiertas —baja/media— hasta cumplir 30 días, una por
  empresa mencionada en la lista. En lectura quedan fuera del conteo
  abierto desde ya (``stale_noise``, visibles en el historial) y el
  mismo artículo de opinión/lista se pliega entre empresas: es un
  artículo, no un hecho por ticker. Rumor, hecho rutinario, regla del
  usuario, filing e invalidación de tesis no entran en esta vía.
- «critical» exige lado adverso confirmado: dirección negativa
  declarada, titular adverso inequívoco, filing enlazado o la regla
  explícita del usuario. Una materialidad alta sin dirección (el
  productor la conocía y no la pasaba a la alerta) no es una crítica:
  como mucho «high» hasta confirmar el lado del hecho.
- Dedup real: mismo hecho disparado por varias reglas (misma empresa,
  familia de alerta y URL fuente, o mismo titular normalizado el mismo
  día aunque cada medio enlace su copia) se pliega
  en un representante con ``grouped_count``. El badge y la lista cuentan
  representantes, así que ambos cuadran. En noticias la identidad es
  multi-clave (evento enlazado, titular-día y URL): una copia con
  ``news_event_id`` y otra solo con el titular del mismo día son el
  mismo hecho aunque ninguna clave coincida con la primera que se
  eligió para la otra (duplicados ASTS en la bandeja). La misma
  historia reescrita por otro medio (URL y titular propios, el clúster
  que Noticias agrupa en una fila «N fuentes») también se pliega, con
  el mismo criterio de firma/ventana del clúster, y el impacto del
  representante es el de la historia: copias del mejor género con
  signos opuestos son «mixed» y no encabezan como crítica, igual que
  en Noticias. En reglas de
  precio solo se pliegan copias de la misma regla, condición exacta y
  observación. Un titular redondeado o la URL de la ficha no
  identifica un cruce.
- Un mismo documento fuente (misma empresa y URL canónica) disparado
  por productores de familias distintas —noticia, insider, filing o
  invalidación de tesis sobre ese filing— es UN hecho: la identidad
  documental no se parte por familia. Antes un Form 4 contaba como
  insider y otra vez como filing/noticia sobre el mismo documento
  SEC, inflando abiertos y «por revisar». Precio/valoración sobre la
  misma ficha siguen siendo acciones distintas y no se pliegan así.
"""

from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter, deque
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from urllib.parse import parse_qsl, urlencode, urlparse

# Criterio editorial ÚNICO (Noticias = bandeja = campana): género,
# genérica de mercado y promocional se clasifican en news_relevance,
# que es quien capa la materialidad servida (opinión/lista/promocional
# 2, rumor/analista 6, genérica 4). La copia local de los regex se
# desincronizó (futuros/apertura europea/premarket y listicles
# promocionales capaban en Noticias y salían críticos en la bandeja
# si el llamador no marcaba promotional): importar, no duplicar.
from app.services.news_relevance import (
    is_generic_market_headline,
    is_promotional_noise,
    opinion_list_rumor_reason,
)

SEVERITIES = ("critical", "high", "medium", "low", "info")
_RANK = {name: index for index, name in enumerate(SEVERITIES)}

CRITICAL_MAX_AGE = timedelta(days=14)
HIGH_MAX_AGE = timedelta(days=30)
LOW_MAX_AGE = timedelta(days=90)

# Tipos que son oportunidad/resumen/seguimiento: jamás «critical» ni
# «high» aunque su motor los puntúe al máximo (nivel 4 de
# DCA/valoración = oportunidad, no riesgo).
OPPORTUNITY_PREFIXES = (
    "dca", "valuation", "daily_digest", "session_briefing", "screener",
    "screen_", "savings", "portfolio_data", "earnings_reminder",
    "macro_reminder", "entry_level", "watchlist_digest",
)

# Avisos de ESTADO automático: el nivel actual de una empresa sustituye
# al anterior; no son hechos distintos que se acumulen abiertos.
STATE_LEVEL_PREFIXES = ("dca_level", "valuation_level", "entry_level")
# Periódicos: la edición de hoy sustituye a la de ayer; acumular una
# fila abierta por día convertía el total en el historial de envíos.
PERIODIC_STATE_TYPES = frozenset({
    "daily_digest", "session_briefing", "watchlist_digest",
})
# Recordatorios/estado por empresa (o global si no hay empresa): el
# aviso vigente sustituye al anterior del mismo tipo.
REMINDER_STATE_PREFIXES = (
    "earnings_reminder", "macro_reminder", "macro_event",
    "savings", "portfolio_data",
)
# Estado del sistema (watchdogs y pruebas de entrega): describe cómo
# está el servicio ahora, no un hecho de inversión. Se pliega por tipo
# y nunca encabeza la bandeja como crítica/alta.
SYSTEM_STATE_TYPES = frozenset({
    "queue_stuck", "queue_deadletter_growth", "source_health",
    "source_freshness", "db_connection", "delivery_test",
    "typesafe_credit_exhausted",
})
# Ruido informativo caducable del conteo abierto (ver is_stale_noise):
# misma familia y edad que la poda segura de alert_backlog.
STALE_NOISE_MIN_AGE = timedelta(days=30)
STALE_NOISE_PREFIXES = (
    *OPPORTUNITY_PREFIXES,
    *PERIODIC_STATE_TYPES,
    *REMINDER_STATE_PREFIXES,
    *SYSTEM_STATE_TYPES,
    "tracked_news", "news", "insider", "filing", "new_filing",
    "earnings_release", "earnings", "review", "macro", "dividend",
    "claim_", "cripto_senal", "shorts_rising", "contraste_fuentes",
    # Hitos de tesis y avisos regulatorios ya en baja/info: son hechos
    # informativos fechados, no una condición viva; sin esta familia
    # quedaban abiertos para siempre (ni caducaban ni eran archivables)
    # aunque llevaran meses en baja. Crítica/alta/media y regla propia
    # siguen protegidas por las puertas de is_stale_noise.
    "thesis_watch", "regulatory", "cnmv_",
)
# Prefijos, no tipos exactos: thesis_invalidation_filing es la misma
# invalidación de tesis sobre un filing y price_* la misma condición
# viva; con igualdad exacta la variante no quedaba protegida como
# tesis/precio en la poda ni en la caducidad.
_NEVER_STALE = ("price_", "thesis_invalidation")

# Misma banda que valuation_level_provider.PLAUSIBILITY_BAND (no se
# importa: este módulo es proyección de lectura sin dependencias).
PLAUSIBILITY_BAND = (0.2, 5.0)
MAX_ACTIONABLE_PER_COMPANY = 3
_PRICE_TYPES = frozenset({"price_above", "price_below", "price_change"})

# La ingesta y las revisiones pueden registrar un mismo artículo.
# news_alert se conserva para filas antiguas, no es un productor nuevo.
_DIRECTIONAL_REVIEWS = frozenset({"news_potential_invalidation", "news_material_positive"})
TRIAGED_NEWS_TYPES = frozenset({"tracked_news", "news_material_update", "news", "news_alert", *_DIRECTIONAL_REVIEWS})

_GENERIC_TITLES = frozenset({
    "alerta", "alert", "revision necesaria", "revisión necesaria",
    "noticia material", "sin titulo", "sin título",
})
# Títulos plantilla del productor: nombran el trámite, no el hecho.
# «Revisión necesaria: cambio de tesis» con URL seguía contando como
# crítica con titular; no lo es.
_GENERIC_PREFIXES = (
    "revision necesaria", "review needed", "afirmacion clasificada",
    "claim classified", "noticia material", "material news",
    "sin titular", "untitled", "alerta de revision",
)


# Titular sin hecho material de la empresa: contexto de mercado o
# lifestyle/suceso. La genérica de mercado se importa de
# news_relevance (criterio único con Noticias); este patrón local
# añade lifestyle/suceso/explicador que allí vive en nonfinancial.
_GENERIC_NEWS = re.compile(
    r"\b(?:stock market|wall street|market)\s+(?:today|wrap|recap|update|live)\b"
    r"|\bstocks?\s+(?:to watch|making the biggest moves|in focus)\b"
    r"|\bwhat to know\b[^.]{0,60}\b(?:market|stocks?|wall street)\b"
    r"|\b(?:dow|s&p(?:\s?500)?|nasdaq|ibex(?:\s?35)?|stocks?|shares?)\s+"
    r"(?:rises?|rose|falls?|fell|closes?|closed|opens?|opened|edges?|slips?|"
    r"gains?|drops?|dropped|climbs?|sinks?|sube|baja|cae|cierra|abre)\b"
    r"|\b(?:parenting|crianza|horoscope|hor[oó]scopo|recipe|receta|celebrity|"
    r"famos[oa]s?|wedding|boda|divorce|divorcio|gift guide|gu[ií]a de regalos|"
    r"career (?:advice|coach|tips|expert|change|pivot)|indispensable at work|"
    r"work-life balance|salary negotiation|red carpet|alfombra roja|dating|"
    r"relationship advice)\b"
    r"|\b(?:review|rese[ñn]a|gameplay)\b[^.]{0,80}\b(?:game|videojuego|"
    r"videogame|xbox|playstation|nintendo|dlc|trailer|tr[aá]iler|movie|"
    r"pel[ií]cula|restaurant|restaurante)\b"
    # Suceso/tragedia sin hecho material: nunca crítica/alta aunque cite
    # a la empresa y traiga URL (faltaba: solo lifestyle/genérica).
    r"|\b(?:dies|died|killed|dead|death|shooting|shot|murder\w*|crash\w*|"
    r"accident|fire|flood|earthquake|hurricane|tragedy|victims?|injured|"
    r"stabbing|robbery|kidnapping|overdose|suicide|drowning|"
    r"muere|muri[oó]|fallece|falleci[oó]|asesin\w*|tiroteo|accidente|"
    r"incendio|inundaci[oó]n|terremoto|hurac[aá]n|tragedia|v[ií]ctimas?|"
    r"heridos?|atraco|secuestro|sobredosis|suicidio|ahogamiento)\b"
    # Genérica en español y explicador promocional: contexto de mercado
    # o «por qué sube hoy» sin hecho material no es crítica de empresa.
    r"|\b(?:bolsa|mercado|wall street|ibex(?:\s?35)?)\s+(?:hoy|en directo|al cierre|a la apertura)\b"
    r"|\b(?:cierre|apertura)\s+de\s+(?:la bolsa|wall street|los mercados?)\b"
    r"|\b(?:valores|acciones)\s+(?:a seguir|a vigilar|que seguir)\b"
    r"|\bqu[eé]\s+saber\b[^.]{0,60}\b(?:bolsa|mercado|acciones)\b"
    r"|\b(?:best|top)\s+(?:stocks?|acciones)\s+(?:to buy|para comprar|now|ahora)\b"
    r"|\bstocks?\s+to buy now\b|\bacciones\s+para comprar ahora\b"
    r"|\bwhy\s+[^.]{0,60}\bstock\s+is\s+(?:rising|falling|up|down)\b"
    r"|\bpor qu[eé]\s+(?:sube|baja|cae)\s+[^.]{0,40}\bhoy\b",
    re.IGNORECASE,
)
_MATERIAL_EVENT = re.compile(
    r"\b(?:earnings|revenue|guidance|merger|acquisition|takeover|bankruptcy|"
    r"fraud|halt|default|delist\w*|going concern|restatement|dilution|"
    r"offering|sec charges?|"
    r"lawsuit|antitrust|fda|approval|dividend|buyback|layoffs?|recall|"
    r"investigat\w*|resign\w*|contract|resultados|ingresos|"
    r"beneficio|fusi[oó]n|adquisici[oó]n|quiebra|demanda|dividendo|despidos|"
    r"dimite|dimisi[oó]n|contrato|multa|investigaci[oó]n|"
    r"fed|federal reserve|central bank|rate (?:cut|hike)|interest rates?|"
    r"inflation|cpi|payrolls|gdp|tariffs?|recession|bce|tipos de inter[eé]s|"
    r"inflaci[oó]n|aranceles|recesi[oó]n)\b",
    re.IGNORECASE,
)


def _generic_news(row: TriageRow) -> bool:
    if _family(row.alert_type) != "news" and "news" not in (row.alert_type or "").lower():
        return False
    text = _evidence_headline(row)
    if not text:
        return False
    # Unión: el criterio de Noticias (futuros, apertura europea,
    # Ibex 35/bolsa española con el número en medio, premarket movers,
    # market snapshot; «earnings season» no rescata) y el local
    # (lifestyle/suceso/explicador en español). Genérica en Noticias
    # (materialidad <=4) nunca crítica/alta en la bandeja.
    if is_generic_market_headline(text):
        return True
    if not _GENERIC_NEWS.search(text):
        return False
    if _MATERIAL_EVENT.search(text):
        return False
    # La muerte/dimisión de un directivo sí es hecho material.
    if re.search(
        r"\b(?:ceo|chief executive|founder|chair(?:man|woman)?|president|"
        r"director general|fundador|presidente|consejero delegado)\b",
        text, re.IGNORECASE,
    ) and re.search(r"\b(?:dies|died|death|muere|fallece)\b", text, re.IGNORECASE):
        return False
    return True


# Hecho rutinario de empresa: información, no urgencia. El productor
# (materialidad LLM o regla de noticias) lo puntuaba como cualquier
# titular con palabras «graves» —un seminario ANTIFRAUDE heredaba la
# gravedad de «fraude»— y la proyección lo dejaba critical/high si
# traía titular y URL. Aquí se capa a medium en lectura, igual que la
# genérica, sin tocar la fila ni la regla.
_ROUTINE_NEWS = re.compile(
    r"\b(?:seminar|webinar|conference|congress|symposium|summit|workshop|"
    r"seminario|congreso|jornada|jornadas|conferencia|foro|simposio|cumbre|"
    r"anti[- ]?fraud (?:awareness|campaign|seminar|webinar|conference|week)|"
    r"campaña antifraude|semana antifraude|"
    r"appoint(?:s|ed|ment|ments)?|names? .{0,40} as (?:the )?(?:new )?"
    r"(?:ceo|chief|cfo|coo|president|chair|director|head)|"
    r"nombramiento|nombra(?:do|da|miento)?|designa(?:do|da|ción)?|"
    r"launch(?:es|ed|ing)?|lanzamiento|lanza|presenta (?:su |el |la )?"
    r"(?:nuevo|nueva)|unveil(?:s|ed)?|introduc(?:es|ed|ing)|"
    r"award(?:s|ed)?|premio|galardón|sponsor(?:s|ed|ship)?|patrocin\w*|"
    r"anniversary|aniversario|inaugur\w*)\b",
    re.IGNORECASE,
)
# El mismo titular deja de ser rutinario si trae el hecho grave: la
# dimisión que provoca el nombramiento, la investigación/acusación
# contra la empresa (no el seminario SOBRE fraude), el retraso o la
# retirada del lanzamiento, o un hecho financiero de primer orden.
_ROUTINE_OVERRIDE = re.compile(
    r"\b(?:resign\w*|dimite|dimisi[oó]n|fired|sacked|despid\w*|"
    r"under investigation|investigation into|investigated for|"
    r"investigada? por|acusad\w*|charged with|indicted|fraud charges?|"
    r"lawsuit|demanda|delay(?:s|ed)?|retras\w*|cancel\w*|recall|"
    r"retirada|banned|prohib\w*|earnings|guidance|merger|acquisition|"
    r"takeover|bankruptcy|quiebra|fusi[oó]n|adquisici[oó]n|resultados|"
    r"dividend|dividendo|layoffs?|multa|fine[ds]?|sanción|"
    r"dies|died|death|muere|fallece)\b",
    re.IGNORECASE,
)


# Resolución favorable: el riesgo se cierra (desestimación, absolución,
# cargos retirados, investigación sin cargos). El titular trae palabras
# «graves» (demanda, cargos, investigación) y heredaba su severidad
# aunque el hecho es el contrario: ya no exige acción hoy.
_FAVORABLE_RESOLUTION = re.compile(
    r"\b(?:dismiss(?:es|ed|al)?|desestim\w*|charges? (?:dropped|dismissed)|"
    r"drops? (?:the )?(?:charges?|case|lawsuit)|cleared of|acquitted|absuelt\w*|"
    r"wins? (?:the )?(?:lawsuit|case|appeal|court relief)|gana (?:la )?(?:demanda|el juicio)|"
    r"favorable (?:ruling|decision)|fallo favorable|sentencia favorable|"
    r"investigation (?:closed|ends?) (?:with )?no (?:charges?|action)|"
    r"no charges? (?:filed|brought)|sin cargos|"
    r"archiva(?:da)? (?:la )?(?:causa|investigaci[oó]n|demanda))\b",
    re.IGNORECASE,
)


# Dos procedimientos en el mismo titular no acreditan por sí solos que
# la clasificación crítica del primer hecho corresponda también al segundo.
_LAWSUIT_ROUNDUP = re.compile(
    r"\b(?:sued|lawsuit|faces? (?:a )?suit)\b[^.]{0,120}\b(?:as|while)\b"
    r"[^.]{0,90}\b(?:sued|lawsuit|faces? (?:a )?suit)\b",
    re.IGNORECASE,
)


# Dirección inferida del titular cuando el productor no la declaró.
# Solo marcadores inequívocos de hecho (no «sube en bolsa hoy», que es
# genérica): resultados, previsiones, dividendo, recomendación, recompra.
_POSITIVE_HEADLINE = re.compile(
    r"\b(?:beats?|tops?|exceeds?|surpass\w*)\b[^.]{0,40}\b(?:estimates?|expectations?|forecasts?|consensus)\b"
    r"|\b(?:raises?|raised|hikes?|lifts?|boosts?|increases?)\b[^.]{0,30}\b(?:guidance|outlook|forecast|dividend|buyback)\b"
    r"|\b(?:dividend (?:increase|hike|raise)|increases? (?:the )?dividend|raises? (?:the )?dividend)\b"
    r"|\b(?:share buyback|buyback (?:program|programme|authorization)|repurchase program)\b"
    r"|\b(?:upgrad\w+|price target (?:raised|increased|hiked))\b"
    r"|\b(?:record (?:revenue|profit|earnings|sales)|all-time high (?:revenue|profit))\b"
    r"|\b(?:supera|bate)\b[^.]{0,40}\b(?:previsi[oó]n(?:es)?|estimaciones|consenso)\b"
    r"|\b(?:sube|eleva|mejora|aumenta)\b[^.]{0,30}\b(?:previsi[oó]n(?:es)?|dividendo|gu[ií]a)\b"
    r"|\b(?:recompra de acciones|dividendo extraordinario|beneficio r[eé]cord|ingresos r[eé]cord)\b"
    r"|\bmejora (?:su |la )?recomendaci[oó]n\b"
    # Aprobación regulatoria, contrato ganado y salto de beneficio/
    # ingresos: hecho positivo material, no riesgo que defender hoy.
    r"|\b(?:fda|regulator\w*|ema) (?:approv\w+|approval|clearance)\b"
    r"|\bapprov\w+\b[^.]{0,30}\b(?:drug|treatment|therapy|device|vaccine)\b"
    r"|\bwins?\b[^.]{0,30}\b(?:contract|deal|order|tender)\b"
    r"|\b(?:profit|revenue|sales|earnings|income) (?:jumps?|surges?|soars?|rises?|grows?|climbs?)\b"
    r"|\baprobaci[oó]n\b[^.]{0,30}\b(?:f[aá]rmaco|medicamento|tratamiento|vacuna)\b"
    r"|\bgana\b[^.]{0,30}\b(?:contrato|concurso|licitaci[oó]n|pedido)\b"
    r"|\b(?:beneficio|ingresos|ventas)\b[^.]{0,30}\b(?:crece\w*|sube\w*|aumenta\w*|se dispara\w*)\b",
    re.IGNORECASE,
)
_NEUTRAL_HEADLINE = re.compile(
    r"\b(?:in line with|meets?)\b[^.]{0,30}\b(?:estimates?|expectations?|forecasts?|consensus)\b"
    r"|\b(?:reaffirms?|maintains?|keeps?)\b[^.]{0,30}\b(?:guidance|outlook|forecast|dividend)\b"
    r"|\b(?:en l[ií]nea con|cumple)\b[^.]{0,30}\b(?:previsi[oó]n(?:es)?|estimaciones|consenso)\b"
    r"|\b(?:mantiene|confirma|reitera)\b[^.]{0,30}\b(?:previsi[oó]n(?:es)?|dividendo|gu[ií]a)\b"
    r"|\bsin cambios en (?:las )?previsi[oó]n(?:es)?\b",
    re.IGNORECASE,
)
_ADVERSE_HEADLINE = re.compile(
    r"\b(?:miss(?:es|ed)?|falls? short of|below)\b[^.]{0,40}\b(?:estimates?|expectations?|forecasts?|consensus)\b"
    r"|\b(?:cuts?|lowers?|reduces?|slashes?|withdraws?|suspends?)\b[^.]{0,30}\b(?:guidance|outlook|forecast|dividend)\b"
    r"|\b(?:downgrad\w+|price target (?:cut|lowered|reduced))\b"
    r"|\b(?:profit warning|warns? on (?:profit|earnings)|guidance cut)\b"
    r"|\b(?:por debajo de|incumple)\b[^.]{0,40}\b(?:previsi[oó]n(?:es)?|estimaciones|consenso)\b"
    r"|\b(?:recorta|rebaja|reduce|suspende|retira)\b[^.]{0,30}\b(?:previsi[oó]n(?:es)?|dividendo|gu[ií]a)\b"
    r"|\b(?:aviso de beneficios|profit warning|rebaja (?:su |la )?recomendaci[oó]n)\b"
    r"|\b(?:fda|regulator\w*|ema) (?:reject\w+|denies|refus\w+)\b"
    r"|\bloses?\b[^.]{0,30}\b(?:contract|deal|order|tender)\b"
    r"|\b(?:profit|revenue|sales|earnings|income) (?:falls?|drops?|declines?|slumps?|shrinks?)\b"
    r"|\bpierde\b[^.]{0,30}\b(?:contrato|concurso|licitaci[oó]n|pedido)\b"
    r"|\b(?:beneficio|ingresos|ventas)\b[^.]{0,30}\b(?:cae\w*|baja\w*|retrocede\w*|se desploma\w*)\b"
    # Hecho grave inequívoco (misma familia que _ROUTINE_OVERRIDE): la
    # dimisión/investigación/retraso/retirada o la muerte de un directivo
    # confirman el lado adverso; sin esto, la regla «crítica solo con
    # lado adverso» degradaba a alta hechos graves con titular verificado.
    r"|\b(?:resign\w*|dimite|dimisi[oó]n|fired|sacked|despid\w*|"
    r"under investigation|investigation into|investigated for|"
    r"investigada? por|acusad\w*|charged with|indicted|fraud charges?|"
    r"delay(?:s|ed)?|retras\w*|recall|retirada)\b"
    r"|\b(?:retira|withdraws?)\b[^.]{0,30}\b(?:producto|product)\b"
    # Restricción/prohibición/sanción regulatoria o comercial: hecho
    # adverso inequívoco (controles de exportación incluidos).
    r"|\b(?:restricci[oó]n|prohibici[oó]n|sanci[oó]n|veto|embargo|"
    r"restriction|prohibition|sanction|ban|export controls?)\b"
    r"|\b(?:ceo|chief executive|founder|chair(?:man|woman)?|president|"
    r"director general|fundador|presidente|consejero delegado)\b"
    r"[^.]{0,40}\b(?:dies|died|death|muere|fallece)\b"
    r"|\b(?:dies|died|muere|fallece)\b[^.]{0,40}\b(?:ceo|chief executive|"
    r"founder|chair(?:man|woman)?|president|director general|fundador|"
    r"presidente|consejero delegado)\b",
    re.IGNORECASE,
)


def _headline_direction_cap(row: TriageRow) -> str | None:
    """Techo por dirección inferida del titular (sin dirección declarada)."""
    text = _evidence_headline(row)
    if not text:
        return None
    positive = bool(_POSITIVE_HEADLINE.search(text))
    adverse = bool(_ADVERSE_HEADLINE.search(text))
    if positive and adverse:
        return "high"  # mixto: se lee hoy, no alarma hasta confirmar
    if positive:
        return "high"
    if adverse:
        return None
    if _NEUTRAL_HEADLINE.search(text):
        return "medium"
    return None


# Sinónimos que escriben productores distintos (LLM, reglas, importes):
# sin normalizar, «bullish»/«favorable»/«alcista» no capaba y la positiva
# heredaba «crítica» de la materialidad.
_DIRECTION_SYNONYMS = {
    "positivo": "positive", "positiva": "positive", "bullish": "positive",
    "favorable": "positive", "alcista": "positive", "up": "positive",
    "negativo": "negative", "negativa": "negative", "bearish": "negative",
    "adverse": "negative", "adverso": "negative", "bajista": "negative",
    "down": "negative",
    "neutro": "neutral", "neutra": "neutral", "neutral": "neutral",
    "mixto": "mixed", "mixta": "mixed", "mixed": "mixed",
}


def normalize_direction(value: str | None) -> str:
    raw = (value or "").strip().lower()
    return _DIRECTION_SYNONYMS.get(raw, raw)


def _direction_cap(row: TriageRow) -> str | None:
    """Techo de severidad por dirección del hecho, o None si no capa.

    «critical» exige lado adverso confirmado en cualquier familia que
    declare dirección (noticia, filing, tesis…): antes solo capaba la
    familia noticia y un hecho positivo de otro tipo heredaba «crítica»
    de su materialidad. Los cruces de precio conservan su criterio: su
    evidencia es la condición que el usuario fijó, no una dirección.
    """
    # El cruce de la regla explícita del usuario conserva su criterio;
    # un cruce automático positivo tampoco es «crítica»: una subida no
    # invalida una tesis.
    if (row.alert_type or "").lower() in _PRICE_TYPES and row.user_rule:
        return None
    direction = normalize_direction(row.impact_direction)
    headline = _evidence_headline(row)
    if _FAVORABLE_RESOLUTION.search(headline):
        return "medium"
    if row.alert_type in TRIAGED_NEWS_TYPES and _LAWSUIT_ROUNDUP.search(headline):
        return "high"
    if row.alert_type == "news_potential_invalidation":
        # El tipo ya declara el lado adverso (espejo de
        # news_material_positive): la dirección neutra/ausente del
        # evento enlazado no lo degrada a media.
        return None
    if row.alert_type == "news_material_positive" or direction == "positive":
        return "high"
    if direction == "neutral":
        return "medium"
    if direction == "mixed":
        return "high"
    if direction == "negative":
        return None
    # Sin dirección declarada (o valor desconocido) manda el titular
    # inequívoco: positivo/neutro no es «crítica» por materialidad.
    return _headline_direction_cap(row)


def _routine_news(row: TriageRow) -> bool:
    if _family(row.alert_type) != "news" and "news" not in (row.alert_type or "").lower():
        return False
    text = _evidence_headline(row)
    if not text or not _ROUTINE_NEWS.search(text):
        return False
    return not _ROUTINE_OVERRIDE.search(text)


def _genre_cap(row: TriageRow) -> str | None:
    """Techo por género editorial del titular, o None si no capa.

    Opinión/lista: «low» (visible, archivable a los 30 días, nunca
    encabeza la bandeja). Rumor y nota de analista: «high» (se lee hoy,
    no alarma como crítica sin hecho de la empresa). Un filing enlazado (``event_form``)
    corrobora el hecho y exime; la regla explícita de precio del
    usuario no es noticia y no pasa por aquí (familia no-noticia).
    """
    if _family(row.alert_type) != "news" and "news" not in (row.alert_type or "").lower():
        return None
    if row.event_form:
        return None
    text = _evidence_headline(row)
    if not text:
        return None
    genre = opinion_list_rumor_reason(text, row.source_name)
    if genre is not None:
        # Opinión/lista: materialidad <=2 en Noticias => baja aquí.
        # Rumor/analista: materialidad <=6 => alta como mucho.
        return "high" if genre[0] in ("rumor", "analyst") else "low"
    if is_promotional_noise(headline=text, text=""):
        # Promocional/listicle/sponsored: materialidad <=2 en
        # Noticias; en la bandeja tampoco encabeza como media/crítica
        # aunque el llamador no marcara row.promotional (ese flag
        # mezcla genérica/lifestyle, que capa a media, con clickbait).
        return "low"
    return None


# Sufijos de bolsa frecuentes: SAN.MC y SAN son la misma empresa a
# efectos de hecho y de cupo. No se toca la clase de acción (BRK.B:
# «B» no es sufijo de bolsa de esta lista).
_EXCHANGE_SUFFIXES = frozenset({
    "MC", "L", "DE", "PA", "AS", "MI", "SW", "VI", "BR", "LS", "IR",
    "HE", "OL", "ST", "CO", "TO", "AX", "HK", "T", "KS", "SA", "MX",
    "BA", "SN", "F", "BE", "MU", "SG", "DU", "HA", "PR", "WA", "AT",
})


def company_identity(ticker: str | None) -> str:
    """Ticker sin sufijo de bolsa: SAN y SAN.MC son la misma empresa
    para dedup, cupo accionable y peso en cartera."""
    value = (ticker or "").strip().upper().lstrip("$")
    base, dot, suffix = value.rpartition(".")
    if dot and base and suffix in _EXCHANGE_SUFFIXES:
        return base
    return value


def _company_key(row: TriageRow):
    ticker = company_identity(row.ticker)
    if ticker:
        return ticker
    return row.company_id or ""


@dataclass
class TriageRow:
    """Fila mínima para triar; el llamador aporta la evidencia que conoce."""

    id: int
    severity: str
    status: str
    alert_type: str
    title: str
    company_id: int | None = None
    ticker: str | None = None
    headline: str | None = None
    event_form: str | None = None
    source_url: str | None = None
    source_name: str | None = None
    event_date: datetime | None = None
    triggered_at: datetime | None = None
    created_at: datetime | None = None
    snoozed_until: datetime | None = None
    user_rule: bool = False
    observation_source: str | None = None
    observation_date: datetime | None = None
    news_event_id: int | None = None
    # Valor justo / precio cuando el productor lo declaró (valoración).
    valuation_ratio: float | None = None
    # Titular promocional/clickbait (news_relevance.is_promotional_noise,
    # calculado por el llamador): no crea crítica ni alta aunque traiga
    # URL, también cuando no hay NewsEvent enlazado que descartar.
    promotional: bool = False
    # Dirección del hecho según el evento enlazado (positive/negative/
    # neutral/mixed); None si el productor no la declaró.
    impact_direction: str | None = None
    price_rule_event: tuple | None = None
    # Identidad de estado declarada por el productor cuando la empresa
    # no la da (p. ej. el screener guardado de screen_new_matches).
    state_identity: tuple | None = None
    # Salida del triaje.
    effective_severity: str = field(default="info")
    grouped_count: int = field(default=0)
    implausible: bool = field(default=False)
    # Ruido informativo caducado: fuera del conteo abierto, en historial.
    stale_noise: bool = field(default=False)
    # Ruido editorial (opinión/lista/genérica/promocional), cacheado al
    # triar: la proyección de miles de filas no repite los regex.
    editorial_noise: bool | None = field(default=None)


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _tokens(text: str | None) -> list[str]:
    folded = unicodedata.normalize("NFD", (text or "").casefold())
    plain = "".join(ch for ch in folded if unicodedata.category(ch) != "Mn")
    return re.findall(r"[a-z0-9]+", plain)


@lru_cache(maxsize=8192)
def normalize_headline(text: str | None) -> str:
    """Titular comparable: sin tildes, sin prefijo de ticker ni medio final."""
    value = (text or "").strip()
    # «NVDA: titular» / «NVDA titular» es etiqueta del feed, no identidad.
    value = re.sub(r"^\$?[A-Z][A-Z0-9.\-]{0,9}\s*[:\-–]\s+", "", value)
    # Sufijo « - Medio» de agregadores: la misma historia, otro medio.
    value = re.sub(r"\s+-\s+[^-]{2,60}$", "", value)
    return " ".join(_tokens(value))


def _dedup_headline(row: TriageRow) -> str:
    """Titular comparable para identidad: sin el ticker como token suelto.

    «Apple (AAPL) recorta…» y «Apple recorta…» son el mismo titular; el
    ticker entre paréntesis es etiqueta del feed, no parte del hecho.
    Solo tickers de un token (AAPL, ASTS): BRK.B tokeniza «brk b» y
    quitar la «b» plegaría titulares distintos. Espejo en
    lib/alerts/triggered-groups.ts (headlineDayKey).
    """
    headline = normalize_headline(_evidence_headline(row))
    ticker = company_identity(row.ticker).lower()
    if ticker and re.fullmatch(r"[a-z]{2,}", ticker):
        headline = " ".join(
            token for token in headline.split() if token != ticker)
    return headline


def _safe_url(value: str | None) -> str | None:
    if not value or not str(value).strip():
        return None
    try:
        parsed = urlparse(str(value).strip())
        host = parsed.hostname
        # Evaluar también el puerto aquí: urllib lo valida al acceder.
        if parsed.port == 0:
            return None
    except ValueError:
        return None
    if parsed.scheme in ("http", "https") and host:
        return str(value).strip()
    return None


@lru_cache(maxsize=8192)
def _canonical_url(value: str | None) -> str | None:
    url = _safe_url(value)
    if not url:
        return None
    parsed = urlparse(url)
    # La SEC usa /ix?doc=... para documentos distintos. Solo se ignoran
    # parámetros de campaña, no el identificador ni las mayúsculas de la ruta.
    params = [
        (key, val) for key, val in parse_qsl(parsed.query, keep_blank_values=True)
        if not key.lower().startswith("utm_") and key.lower() not in ("gclid", "fbclid", "msclkid")
    ]
    query = urlencode(sorted(params, key=lambda pair: pair[0]))
    port = f":{parsed.port}" if parsed.port else ""
    # Sindicación: www y la edición /amp del mismo artículo no son otro
    # hecho (la copia AAPL con www…/amp y la canónica contaban dos).
    host = parsed.hostname.removeprefix("www.")
    path = parsed.path.rstrip("/")
    if path.lower().endswith("/amp"):
        path = path[:-4].rstrip("/")
    return f"{host}{port}{path}?{query}"


def _evidence_headline(row: TriageRow) -> str:
    if row.headline and row.headline.strip():
        return row.headline.strip()
    if "news" not in row.alert_type.lower():
        return row.title.strip()
    # En noticias el título genérico de la regla no es el del hecho.
    # Las antiguas sí podían llevarlo incrustado (igual que la tarjeta).
    if row.alert_type != "tracked_news":
        return ""
    match = re.match(r"^(?:Noticia sobre|News about) [^:]+:\s*(.+)$", row.title.strip(), re.I)
    return match.group(1).strip() if match else ""


def _headline_ok(row: TriageRow) -> bool:
    if row.event_form:
        return True
    # En la invalidación de tesis el título de la regla no es el titular
    # del hecho (espejo de hasVerifiableHeadline en la vista): sin
    # titular de origen no hay crítica/alta accionable, traiga enlace.
    if (row.alert_type or "").lower() == "thesis_invalidation" and not (
        row.headline and row.headline.strip()
    ):
        return False
    text = _evidence_headline(row)
    normalized = normalize_headline(text)
    if normalized in _GENERIC_TITLES:
        return False
    if normalized.startswith(_GENERIC_PREFIXES):
        return False
    return len(_tokens(text)) >= 3


def _implausible(row: TriageRow) -> bool:
    ratio = row.valuation_ratio
    if ratio is None:
        return False
    if not math.isfinite(ratio) or ratio <= 0:
        return True
    low, high = PLAUSIBILITY_BAND
    return not low * (1 - 1e-9) <= ratio <= high * (1 + 1e-9)


def _article_url(value: str | None) -> bool:
    """URL verificable DEL HECHO: artículo/documento, no la portada del
    medio ni un host local. «https://reuters.com/» no verifica ningún
    titular concreto y no puede sostener una crítica."""
    url = _safe_url(value)
    if not url:
        return False
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if host in ("localhost", "127.0.0.1", "0.0.0.0", "::1") or host.endswith(".local"):
        return False
    return bool(parsed.path.strip("/") or parsed.query)


def _evidence(row: TriageRow) -> tuple[bool, bool]:
    """(fuente verificable, alguna fuente declarada)."""
    if _article_url(row.source_url):
        return True, True
    if _safe_url(row.source_url):
        # Enlace declarado pero no verificable del hecho (portada/local).
        return False, True
    if row.observation_source and (row.observation_date or row.triggered_at):
        return True, True
    if row.source_name and str(row.source_name).strip():
        return False, True
    return False, False


def _age(row: TriageRow, now: datetime) -> timedelta | None:
    at = _aware(row.event_date) or _aware(row.triggered_at) or _aware(row.created_at)
    if at is None:
        return None
    return now - at


def _cap(severity: str, cap: str) -> str:
    return severity if _RANK[severity] >= _RANK[cap] else cap


def effective_severity(row: TriageRow, now: datetime) -> str:
    """Severidad visible de una alerta; nunca sube la guardada."""
    severity = row.severity if row.severity in _RANK else "info"
    row.implausible = _implausible(row)
    if severity == "info":
        return "info"
    if row.implausible:
        # Extremo de valoración: cifra a revisar, no oportunidad.
        severity = _cap(severity, "low")
    alert_type = (row.alert_type or "").lower()
    opportunity = alert_type.startswith(OPPORTUNITY_PREFIXES) and not row.user_rule
    if opportunity:
        severity = _cap(severity, "medium")
    if alert_type in SYSTEM_STATE_TYPES and not row.user_rule:
        # Estado del servicio: visible, pero no es una acción de
        # inversión de hoy ni alimenta el badge como crítica/alta.
        severity = _cap(severity, "medium")
    if (
        severity == "critical"
        and not row.user_rule
        and not row.event_form
        and alert_type not in ("thesis_invalidation", "news_potential_invalidation")
        and _family(alert_type) == "news"
        and normalize_direction(row.impact_direction) != "negative"
        and not _ADVERSE_HEADLINE.search(_evidence_headline(row))
    ):
        # Crítica sin lado adverso confirmado: la materialidad del
        # productor no basta. Positiva/neutra/mixta ya capan por
        # dirección; esto cubre la dirección desconocida o perdida.
        severity = "high"
    # Estos clasificadores no pueden bajar de medium y low respectivamente.
    # No ejecutar regex editoriales en las filas ya por debajo del techo.
    if _RANK[severity] < _RANK["medium"]:
        direction_cap = _direction_cap(row)
        if direction_cap is not None:
            severity = _cap(severity, direction_cap)
    if _RANK[severity] < _RANK["low"]:
        genre_cap = _genre_cap(row)
        if genre_cap is not None:
            severity = _cap(severity, genre_cap)
    if (
        severity == "critical"
        and not row.user_rule
        and not row.event_form
        and _family(alert_type) == "news"
        and not _MATERIAL_EVENT.search(_evidence_headline(row))
        and not _ADVERSE_HEADLINE.search(_evidence_headline(row))
        and not _POSITIVE_HEADLINE.search(_evidence_headline(row))
    ):
        # Crítica solo con hecho material confirmado en el titular (o
        # filing enlazado): la materialidad por vocabulario del cuerpo
        # y la dirección negativa del productor convertían una opinión
        # («priced for perfection», 10-dic) en crítica por encima del
        # cierre confirmado de una adquisición (18-dic, alta por ser
        # positivo). Sin hecho declarado en el titular es, como mucho,
        # alta: se lee hoy, no alarma como riesgo confirmado.
        severity = "high"
    # La tesis no degrada por genérica/rutinaria como una noticia suelta
    # (la regla ya filtró el hecho), pero sí pasa la puerta de titular
    # de abajo. Espejo de displaySeverity; sin el espejo la campana y
    # la bandeja pintarían severidades distintas.
    thesis = alert_type == "thesis_invalidation"
    if _RANK[severity] < _RANK["medium"] and not thesis and (
        row.promotional or _generic_news(row) or _routine_news(row)
    ):
        # Clickbait, genérica de mercado, lifestyle o hecho rutinario
        # (seminario, nombramiento, lanzamiento): visible, pero nunca
        # encabeza la bandeja ni alimenta el badge como crítica/alta.
        severity = _cap(severity, "medium")
    actionable = row.status == "acknowledged" or is_open(row, now)
    age = _age(row, now)
    if actionable:
        if age is None or age < timedelta(0):
            # Sin fecha del hecho (o futura) no hay urgencia afirmable.
            severity = _cap(severity, "low")
        elif age > LOW_MAX_AGE:
            severity = _cap(severity, "info")
        elif age > HIGH_MAX_AGE:
            severity = _cap(severity, "low")
        elif age > CRITICAL_MAX_AGE:
            # Accionable = última quincena; después es seguimiento.
            severity = _cap(severity, "medium")
    if _RANK[severity] >= _RANK["medium"]:
        return severity
    verifiable, declared = _evidence(row)
    headline_ok = None
    # La invalidación de tesis nace de una noticia: sin titular concreto
    # y fuente no cuenta como crítica/alta accionable, aunque la regla
    # disparada acredite que algo cambió. Inicio la enseñaba «sin
    # titular» y no accionable mientras la campana/bandeja la contaba
    # por revisar (re-test 2026-12-18 sobre e7646fa1). Misma puerta que
    # el resto de la familia noticia y que displaySeverity en la vista.
    # La regla explícita del usuario fuera de noticias (precio,
    # resultados, combinada) conserva su crítica igual que su alta: la
    # evidencia es la condición disparada, no un titular/fuente de
    # noticia. Sin esto, elegir «crítica» en el formulario se guardaba
    # en la regla pero la bandeja/contador la degradaban a alta/media
    # si la observación no traía fuente, mientras la vista
    # (displaySeverity, auto-evidenciada) la pintaba crítica. Noticias
    # y tesis siguen pasando la puerta: opinión/genérica ya caparon
    # arriba y sin titular/fuente no hay crítica accionable.
    user_self_evidencing = (
        row.user_rule and _family(alert_type) != "news"
        and alert_type != "thesis_invalidation"
    )
    if severity == "critical" and not user_self_evidencing:
        headline_ok = _headline_ok(row)
        if not headline_ok or not verifiable:
            # Sin titular/fuente verificable no es crítica accionable:
            # high solo si hay fuente declarada Y titular concreto.
            severity = "high" if (declared and headline_ok) else "medium"
    # La regla explícita del usuario conserva su alta solo fuera de
    # noticias (precio/cartera: la condición disparada es la evidencia).
    # Una noticia de regla sin titular/fuente se degrada igual que la
    # automática: la campana contaba esa alta y la bandeja la pintaba
    # media (displaySeverity), y los contadores no cuadraban.
    if severity == "high" and (not row.user_rule or "news" in alert_type or thesis) and (
        not (headline_ok if headline_ok is not None else _headline_ok(row))
        or not declared
    ):
        severity = "medium"
    if row.status == "acknowledged":
        severity = _cap(severity, "medium")
    return severity


def _family(alert_type: str) -> str:
    value = (alert_type or "").lower()
    if value in TRIAGED_NEWS_TYPES or value == "thesis_invalidation":
        # La invalidación nace de la misma noticia: mismo hecho, misma
        # familia a efectos de dedup y de genérica sin hecho material.
        return "news"
    if value.startswith("insider"):
        return "insider"
    if "filing" in value or value in ("new_filing", "earnings_release"):
        return "filing"
    return value


def _valid_id(value: object) -> bool:
    return type(value) is int and value > 0  # bool también es int


def price_rule_event(alert_type: str, row_id: int, metadata: dict, observation: dict) -> tuple | None:
    """Identidad de lectura del disparo, sin consultar la regla actual (editable).

    Una fila antigua sin datos de regla conserva su fuente documental.
    Si hay datos de regla pero no prueban una coincidencia, se conserva la fila.
    """
    if alert_type not in _PRICE_TYPES:
        return None
    if not any(key in metadata for key in ("alert_rule_id", "condition", "observation")):
        return None
    separate = ("row", row_id)
    rule_id = metadata.get("alert_rule_id")
    condition = metadata.get("condition")
    if not _valid_id(rule_id) or not isinstance(condition, dict):
        return separate
    operator = condition.get("operator")
    if operator not in (">", ">=", "<", "<=", "==", "!="):
        return separate
    value = condition.get("value")
    if type(value) not in (int, float, str):
        return separate
    try:
        threshold = Decimal(str(value))
    except InvalidOperation:
        return separate
    if not threshold.is_finite():
        return separate

    if alert_type == "price_change":
        price_ids = observation.get("price_ids")
        basis = observation.get("basis")
        if (
            observation.get("kind") != "price_change_percent"
            or basis not in ("close", "adj_close")
            or not isinstance(price_ids, list)
            or len(price_ids) != 2
            or not all(map(_valid_id, price_ids))
            or price_ids[0] == price_ids[1]
        ):
            return separate
        source = (basis, *price_ids)
        day = observation.get("latest_date")
    else:
        ids = [key for key in ("market_price_id", "position_id") if key in observation]
        if (
            observation.get("kind") != "market_price"
            or len(ids) != 1
            or not _valid_id(observation[ids[0]])
        ):
            return separate
        source = (ids[0], observation[ids[0]])
        day = observation.get("date")
    if not isinstance(day, str):
        return separate
    try:
        observed_on = date.fromisoformat(day)
    except ValueError:
        return separate
    return (rule_id, operator, threshold, source, observed_on)


def state_key(row: TriageRow) -> tuple | None:
    """Identidad de un aviso de estado automático, o None si es un hecho.

    Nivel DCA/valoración/entry: la empresa (sin sufijo de bolsa) y el
    tipo; el nivel y el periodo son el VALOR del estado, no su identidad.
    Screener: la identidad que declara el productor. Sin empresa ni
    identidad declarada no se adivina: dos avisos sin empresa no son el
    mismo estado. Una regla del usuario nunca entra aquí.
    """
    if row.user_rule:
        return None
    if row.state_identity is not None:
        return ("state", *row.state_identity)
    alert_type = (row.alert_type or "").lower()
    if alert_type.startswith(STATE_LEVEL_PREFIXES):
        company = _company_key(row)
        if company:
            return ("state", company, alert_type)
    if (
        alert_type in PERIODIC_STATE_TYPES
        or alert_type in SYSTEM_STATE_TYPES
        or alert_type.startswith(REMINDER_STATE_PREFIXES)
    ):
        # Periódico/recordatorio/sistema: la edición o estado vigente
        # sustituye al anterior. Sin empresa la identidad es el tipo
        # (un digest global, una cola); con empresa, empresa+tipo.
        return ("state", _company_key(row) or "", alert_type)
    return None


def _editorial_noise(row: TriageRow) -> bool:
    """Opinión/lista, genérica o promocional sin hecho que lo corrobore.

    Es el ruido que el productor ya no crea como aviso; en lectura no
    puede seguir contando como abierto solo porque la fila es antigua.
    Un filing enlazado corrobora el hecho y la invalidación de tesis
    es la regla del usuario disparada: ninguno de los dos es ruido
    editorial aunque el titular suene a opinión.
    """
    if row.editorial_noise is not None:
        return row.editorial_noise
    if row.user_rule or row.event_form:
        row.editorial_noise = False
        return False
    if (row.alert_type or "").lower() == "thesis_invalidation":
        row.editorial_noise = False
        return False
    if _family(row.alert_type) != "news" and "news" not in (row.alert_type or "").lower():
        row.editorial_noise = False
        return False
    row.editorial_noise = (
        _genre_cap(row) == "low"
        or row.promotional
        or _generic_news(row)
    )
    return row.editorial_noise


def is_stale_noise(row: TriageRow, now: datetime) -> bool:
    """¿Ruido fuera del conteo abierto (visible en el historial)?

    Dos vías: el ruido editorial heredado (opinión/lista/genérica/
    promocional, ver ``_editorial_noise``) sale del conteo desde ya,
    porque el productor actual ni lo crearía; el resto del ruido
    informativo caduca a los 30 días (misma política que la poda
    segura de alert_backlog, que sigue exigiendo esa edad para
    archivar en bloque: salir del conteo no es archivarse solo).
    Solo ``open``: lo reconocido o silenciado por el usuario sigue
    su vía, y precio/tesis/regla propia nunca caducan solos.
    """
    if row.status != "open" or row.user_rule:
        return False
    if _editorial_noise(row):
        return True
    if row.effective_severity not in ("low", "info"):
        return False
    alert_type = (row.alert_type or "").lower()
    if alert_type.startswith(_NEVER_STALE) or not alert_type.startswith(STALE_NOISE_PREFIXES):
        return False
    at = _aware(row.triggered_at) or _aware(row.created_at)
    return at is not None and now - at >= STALE_NOISE_MIN_AGE


def dedup_key(row: TriageRow) -> tuple:
    """Identidad del hecho, no de la fila: varias reglas, un aviso."""
    # Identidad de empresa por ticker cuando consta: dos filas Company
    # del mismo ticker (copias por tenant/ingesta) son la misma empresa
    # a efectos de hecho; con company_id primero no deduplicaban y la
    # campana contaba el mismo aviso dos veces.
    company = _company_key(row)
    family = _family(row.alert_type)
    # Estado automático: una sola identidad por empresa/tipo (o screener),
    # sin que el titular con el nivel/fecha de cada periodo lo separe.
    state = state_key(row)
    if state is not None:
        return state
    # El evento enlazado manda sobre la URL: varias reglas sobre la
    # misma noticia pueden guardar source_url distintas (agregador,
    # medio, ficha) y son un solo hecho, no uno por URL.
    if family == "news" and row.news_event_id is not None:
        return (company, "news", row.news_event_id)
    # Sindicación: la misma historia republicada por varios medios trae
    # URL distinta por copia; titular normalizado + empresa + día del
    # hecho la identifica sin plegar una recurrencia de otro día. Las
    # revisiones direccionales conservan familia propia: positiva e
    # invalidación sobre el mismo titular son decisiones distintas.
    if family == "news" and row.alert_type not in _DIRECTIONAL_REVIEWS:
        headline = _dedup_headline(row)
        at = _aware(row.event_date) or _aware(row.triggered_at) or _aware(row.created_at)
        if headline and len(headline.split()) >= 4 and at is not None:
            return (company, "news", "headline-day", headline, at.date().isoformat())
    url = _canonical_url(row.source_url)
    if family in _PRICE_TYPES:
        if row.price_rule_event is not None:
            return (company, family, "rule", row.price_rule_event)
        # Sin identidad, ni el titular (pierde signos y redondea) ni
        # la ficha genérica de una regla prueban que dos avisos sean uno.
        if row.user_rule or not url:
            return (company, family, "id", row.id)
    if url:
        # Solo productores del mismo hecho documental comparten identidad.
        # Dos condiciones de precio o una valoración pueden enlazar la
        # misma ficha de cotización y exigir acciones independientes.
        kind = row.alert_type.lower()
        # Un documento, un hecho, también entre familias: el mismo
        # Form 4/8-K disparado como insider, filing, noticia o
        # invalidación de tesis sobre ese documento no son tres avisos
        # por revisar. La empresa y la URL canónica ya acotan el hecho;
        # partir además por familia solo duplicaba el conteo.
        if family in ("news", "insider", "filing"):
            document_family = "document"
        else:
            document_family = kind
        return (company, "url", document_family, url)
    if row.news_event_id is not None:
        return (company, "news", row.news_event_id)
    headline = _dedup_headline(row)
    if headline:
        # Un titular sin enlace ni evento común no prueba que una revisión
        # positiva y una posible invalidación sean la misma decisión.
        if row.alert_type in _DIRECTIONAL_REVIEWS:
            family = row.alert_type
        return (company, family, "headline", headline)
    return (company, family, "id", row.id)


def dedup_keys(row: TriageRow) -> tuple[tuple, ...]:
    """Claves de identidad del hecho; en noticias, todas las que consten.

    Elegir una sola clave por fila (evento > titular-día > URL) dejaba
    duplicados cuando dos copias del mismo hecho traían evidencias
    distintas: la enlazada al evento se agrupaba por ``news_event_id``
    y la sindicada sin enlace por titular-día, y nunca se encontraban.
    Fuera de noticias se conserva la clave única de ``dedup_key``: un
    titular repetido no debe plegar dos documentos distintos.
    """
    if state_key(row) is not None or _family(row.alert_type) != "news":
        return (dedup_key(row),)
    company = _company_key(row)
    keys: list[tuple] = []
    if row.news_event_id is not None:
        keys.append((company, "news", row.news_event_id))
    if row.alert_type not in _DIRECTIONAL_REVIEWS:
        headline = _dedup_headline(row)
        at = _aware(row.event_date) or _aware(row.triggered_at) or _aware(row.created_at)
        if headline and len(headline.split()) >= 4 and at is not None:
            keys.append((company, "news", "headline-day", headline, at.date().isoformat()))
    url = _canonical_url(row.source_url)
    if url:
        keys.append((company, "url", "document", url))
    if (
        _genre_cap(row) == "low" and not row.user_rule and not row.event_form
        and (row.alert_type or "").lower() != "thesis_invalidation"
    ):
        # Opinión/lista: el mismo artículo menciona a varias empresas y
        # creaba un abierto por ticker («listas ajenas»). Es un artículo,
        # no un hecho por empresa: la identidad editorial ignora la
        # empresa y ``grouped_count`` declara las copias plegadas. Un
        # hecho material con la misma URL no entra aquí: su titular no
        # es de género opinión/lista.
        if url:
            keys.append(("editorial", "url", url))
        headline = _dedup_headline(row)
        at = _aware(row.event_date) or _aware(row.triggered_at) or _aware(row.created_at)
        if headline and len(headline.split()) >= 4 and at is not None:
            keys.append(
                ("editorial", "headline-day", headline, at.date().isoformat()))
    return tuple(keys) or (dedup_key(row),)


# Misma historia reescrita por otro medio: en Noticias el clúster
# (news_story_cluster.same_story) la agrupa en una fila con «N fuentes»,
# pero la alerta de cada copia llegaba aquí con URL y titular propios y
# solo plegaba por identidad exacta (evento/titular-día/URL): tres
# tarjetas del mismo hecho, cada una con su severidad e impacto
# (crítica negativa, alta positiva, media neutra). Espejo mínimo del
# criterio del clúster: misma
# empresa, ventana de 48 h y firma de tokens con solape fuerte
# (Jaccard >= 0,50, contención >= 0,65 o >= 2 tokens distintivos).
# Cifras distintas en el titular son hechos distintos (precio objetivo
# 110 frente a 95) y dos revisiones direccionales opuestas sobre la
# historia son decisiones distintas: ninguno de los dos se pliega.
_STORY_STOPWORDS = frozenset({
    "the", "a", "an", "and", "or", "of", "to", "in", "on", "for", "with",
    "as", "at", "by", "from", "over", "after", "amid", "says", "said",
    "its", "it", "is", "are", "was", "were", "be", "been", "has", "have",
    "had", "will", "would", "could", "can", "may", "might", "new", "now",
    "this", "that", "these", "those", "his", "her", "their", "our",
    "your", "per", "via", "into", "than", "then", "when", "while",
    "what", "which", "who", "how", "why", "not", "no", "up", "out",
    "about", "against", "between", "under", "again", "here", "there",
    "all", "any", "both", "each", "more", "most", "other", "some",
    "such", "only", "own", "same", "so", "too", "very", "just", "but",
    "if", "because", "until", "also", "us", "we", "you", "they", "them",
    "he", "she", "do", "does", "did", "don",
    "el", "la", "los", "las", "un", "una", "unos", "unas", "de", "del",
    "al", "y", "o", "en", "con", "por", "para", "que", "se", "su", "sus",
    "es", "son", "fue", "han", "ha", "como", "tras", "ante", "segun",
    "mas", "ya", "si", "este", "esta", "estos", "estas", "ese", "esa",
    "lo", "le", "les", "mi", "tu", "nos", "me", "te", "ser", "estar",
    "hace", "desde", "hasta", "donde", "cuando", "quien", "cual",
    "cuales", "esto", "eso",
})
# Vocabulario financiero genérico: no distingue una historia de otra
# (espejo de news_story_cluster._GENERIC_FINANCE, con formas stemmed).
_STORY_GENERIC = frozenset({
    "earnings", "earning", "revenue", "shares", "share", "stock",
    "stocks", "price", "target", "rating", "ratings", "upgrade",
    "upgrades", "downgrade", "downgrades", "analyst", "analysts",
    "market", "markets", "investor", "investors", "guidance", "profit",
    "profits", "quarter", "quarterly", "results", "result", "growth",
    "outlook", "forecast", "dividend", "buyback", "stake", "position",
    "holdings", "holding", "bolsa", "acciones", "mercado", "mercados",
    "resultados", "resultado", "beneficio", "beneficios", "dividendo",
    "compra", "venta", "recomendacion", "analistas", "precio",
    "objetivo", "titulos", "valores", "inversores", "inversion",
    "crecimiento", "prevision", "trimestre", "trimestral",
    "historia", "historias", "portada", "noticia", "noticias",
    "titular", "titulares", "prensa", "headline", "headlines",
    "article", "articles",
})
_STORY_WINDOW = timedelta(hours=48)


def _story_stem(token: str) -> str:
    if len(token) > 4 and token.endswith("s") and not token.endswith(
            ("ss", "us", "is")):
        return token[:-1]
    return token


def _story_signature(row: TriageRow) -> set[str]:
    ticker = company_identity(row.ticker).lower()
    return {
        _story_stem(token)
        for token in _tokens(_evidence_headline(row))
        # Las cifras de un dígito también son identidad («informe 1»
        # frente a «informe 2»): sin ellas la guarda de cifras
        # distintas no veía el número y la plantilla plegaba hechos.
        if token not in _STORY_STOPWORDS and token != ticker
        and (len(token) > 1 or token.isdigit())
    }


def _story_distinctive(tokens: set[str]) -> set[str]:
    return {
        token for token in tokens
        if token.isalpha() and len(token) >= 7
        and token not in _STORY_GENERIC
    }


def _story_date(row: TriageRow) -> datetime | None:
    return _aware(row.event_date) or _aware(row.triggered_at) or _aware(row.created_at)


@dataclass(frozen=True, slots=True)
class _StoryMatch:
    signature: set[str]
    numbers: set[str]
    distinctive: set[str]
    alert_type: str
    stateless: bool


def _story_match(row: TriageRow, signature: set[str]) -> _StoryMatch:
    return _StoryMatch(
        signature=signature,
        numbers={token for token in signature if token.isdigit()},
        distinctive=_story_distinctive(signature),
        alert_type=(row.alert_type or "").lower(),
        stateless=state_key(row) is None,
    )


def _same_story_rewrite(a: _StoryMatch, b: _StoryMatch) -> bool:
    """¿Dos candidatas de la misma empresa y ventana son una reescritura?"""
    if not a.stateless or not b.stateless:
        return False
    if (
        a.alert_type != b.alert_type
        and a.alert_type in _DIRECTIONAL_REVIEWS
        and b.alert_type in _DIRECTIONAL_REVIEWS
    ):
        return False
    sig_a, sig_b = a.signature, b.signature
    if len(sig_a) < 3 or len(sig_b) < 3:
        return False
    if a.numbers and b.numbers and a.numbers.isdisjoint(b.numbers):
        return False
    shared = len(sig_a & sig_b)
    # Dos tokens compartidos es plantilla («nuevo informe…» en un
    # filing y en una nota manual), no la misma historia: el titular
    # literal corto ya pliega por titular-día.
    if shared < 3:
        return False
    union_size = len(sig_a) + len(sig_b) - shared
    if shared / union_size >= 0.50:
        return True
    if shared / min(len(sig_a), len(sig_b)) >= 0.65:
        return True
    # La fila no trae el nombre de la empresa para quitarlo de la
    # firma (el clúster de Noticias sí), así que el camino distintivo
    # exige además solape global: solo el nombre + el tema («AST
    # SpaceMobile satellite…» en un lanzamiento y en un acuerdo,
    # Jaccard ~0,2) no pliega hechos distintos.
    return shared / union_size >= 0.30 and len(a.distinctive & b.distinctive) >= 2


def _genre_tier(row: TriageRow) -> int:
    """0 hecho, 1 rumor/analista, 2 opinión/lista (news_genre_tier)."""
    cap = _genre_cap(row)
    return 2 if cap == "low" else 1 if cap == "high" else 0


def _cluster_impact(group: list[TriageRow]) -> str | None:
    """Impacto DE LA HISTORIA agrupada, espejo de
    news._cluster_served_fields: solo contribuyen las copias del mejor
    género presente (la opinión absorbida no tiñe el hecho) y positivo
    + negativo conviviendo es «mixed», no el signo de la copia que
    tocó de representante. Sin esto la misma historia salía «Mixto»
    en Noticias y «Crítica» (negativa) en Alertas."""
    news = [row for row in group if _family(row.alert_type) == "news"]
    if len(news) < 2:
        return None
    ranked = [(_genre_tier(row), row) for row in news]
    best = min(tier for tier, _ in ranked)
    directions = {
        normalize_direction(row.impact_direction)
        for tier, row in ranked if tier == best
    } & {"positive", "negative", "mixed"}
    if "mixed" in directions or {"positive", "negative"} <= directions:
        return "mixed"
    return next(iter(directions)) if len(directions) == 1 else None


def is_open(row: TriageRow, now: datetime) -> bool:
    until = _aware(row.snoozed_until)
    return row.status == "open" or (row.status == "snoozed" and until is not None and until <= now)


def triage(rows: list[TriageRow], now: datetime | None = None) -> list[TriageRow]:
    """Representantes deduplicados, ordenados por severidad efectiva.

    Dentro de un duplicado se prioriza una copia abierta. Entre las
    abiertas manda la severidad efectiva más alta y, a
    igualdad, el disparo más reciente: el representante es el que el
    usuario debe leer, y ``grouped_count`` dice cuántas copias plegó.
    """
    now = _aware(now) or datetime.now(UTC)
    for row in rows:
        row.effective_severity = effective_severity(row, now)
        # Caducidad ANTES de agrupar y del cupo accionable: sort_key y
        # la elección de representante leen stale_noise, y calcularlo
        # solo al final (como antes) dejaba que una copia caducada
        # representara el hecho frente a su copia fresca y ocupara
        # hueco del cupo por empresa.
        row.stale_noise = is_stale_noise(row, now)
        row.grouped_count = 0

    def sort_key(row: TriageRow) -> tuple:
        at = _aware(row.triggered_at) or _aware(row.created_at)
        # Lo caducado/ruido fuera del conteo ordena tras lo abierto de
        # su severidad: si no, ocupaba huecos de la página dimensionada
        # por el total abierto y expulsaba hechos frescos de la bandeja.
        return (row.stale_noise, _RANK[row.effective_severity],
                -(at.timestamp() if at else 0), -row.id)

    # Union-find sobre las claves de cada fila: compartir CUALQUIER clave
    # (evento, titular-día o URL en noticias) es compartir hecho, también
    # transitivamente a través de una copia que trae dos evidencias.
    parent = list(range(len(rows)))

    def find(index: int) -> int:
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    first_by_key: dict[tuple, int] = {}
    for index, row in enumerate(rows):
        for key in dedup_keys(row):
            first = first_by_key.setdefault(key, index)
            if first != index:
                parent[find(index)] = find(first)

    # Reescrituras de la misma historia (ver _same_story_rewrite): la
    # identidad exacta no las encontraba y cada copia era una tarjeta.
    # Candidatas por los tokens más raros de cada titular dentro de su
    # empresa: las copias comparten los tokens de la historia (los
    # raros), no solo el nombre/tema permanente, y comparar todos los
    # pares de una empresa con miles de filas en 48 h era cuadrático
    # (medido: 2.100 filas plantilla, 9 s). shortcut: un token que
    # indexa >200 filas no genera candidatas (la identidad exacta ya
    # pliega la plantilla idéntica); revisar si un lote real supera
    # ese tamaño por empresa y ventana.
    indexes_by_company: dict[object, list[int]] = {}
    for index, row in enumerate(rows):
        if _family(row.alert_type) == "news" and (company := _company_key(row)):
            indexes_by_company.setdefault(company, []).append(index)
    for indexes in indexes_by_company.values():
        dated = sorted((at, index) for index in indexes if (at := _story_date(rows[index])) is not None)
        # Una empresa sin un solo par de fechas cercano no puede formar
        # aristas de reescritura. Las claves exactas ya se procesaron.
        if not any(at - prev <= _STORY_WINDOW for (prev, _), (at, _) in zip(dated, dated[1:], strict=False)):
            continue
        # Si hay pares, conservar el corpus de frecuencias completo,
        # también las filas sin fecha y las que quedan fuera de ventana.
        signatures = {index: _story_signature(rows[index]) for index in indexes}
        frequency: dict[str, int] = {}
        for index in indexes:
            for token in signatures[index]:
                frequency[token] = frequency.get(token, 0) + 1
        tokens_by_index = {
            index: sorted(signatures[index], key=lambda token: (frequency[token], token))[:4]
            for index in indexes
        }
        bucket_sizes = Counter(token for tokens in tokens_by_index.values() for token in tokens)

        # Conserva el mismo grafo (tokens elegidos, tamaño de cubeta y
        # ventana), pero no almacena todos sus pares. Solo vecinas de una
        # fila y dentro de una empresa; un vecino repetido por varios
        # tokens se compara una vez.
        active: dict[str, deque[tuple[datetime, int]]] = {}
        matches: dict[int, _StoryMatch] = {}

        def match(index: int) -> _StoryMatch:
            if index not in matches:
                matches[index] = _story_match(rows[index], signatures[index])
            return matches[index]

        for at, index in dated:
            candidates: set[int] = set()
            for token in tokens_by_index[index]:
                # El límite incluye filas sin fecha, igual que antes.
                if bucket_sizes[token] > 200:
                    continue
                previous = active.setdefault(token, deque())
                while previous and at - previous[0][0] > _STORY_WINDOW:
                    previous.popleft()
                candidates.update(neighbor for _, neighbor in previous)
                previous.append((at, index))
            for neighbor in candidates:
                root, neighbor_root = find(index), find(neighbor)
                if root != neighbor_root and _same_story_rewrite(match(index), match(neighbor)):
                    parent[root] = neighbor_root

    groups: dict[int, list[TriageRow]] = {}
    for index, row in enumerate(rows):
        groups.setdefault(find(index), []).append(row)
    representatives = []
    for group in groups.values():
        # No hay que comparar estados ni relojes sin otras copias.
        if len(group) == 1:
            representatives.append(group[0])
            continue
        states = {state_key(item) for item in group}
        if len(states) == 1 and None not in states:
            # Estado automático: manda la lectura más reciente, no la de
            # mayor severidad histórica (un nivel 4 de hace un mes no es
            # el estado de hoy si ayer bajó a nivel 1) ni una copia
            # abierta vieja si la última ya se reconoció o resolvió.
            representative = max(
                group,
                key=lambda item: (
                    (_aware(item.triggered_at) or _aware(item.created_at)
                     or datetime.min.replace(tzinfo=UTC)).timestamp(),
                    item.id,
                ),
            )
        else:
            # Dentro del duplicado manda la copia abierta, la severidad
            # efectiva más alta y el disparo más reciente. A igualdad
            # total, la primera copia (id menor): el desempate por id
            # descendente de la ordenación de lista hacía que una
            # reescritura posterior representara la historia en vez del
            # hecho original con la misma severidad y fecha.
            representative = min(
                group,
                key=lambda item: (
                    not is_open(item, now),
                    item.stale_noise,
                    _RANK[item.effective_severity],
                    -((_aware(item.triggered_at) or _aware(item.created_at)
                       or datetime.min.replace(tzinfo=UTC)).timestamp()),
                    item.id,
                ),
            )
        representative.grouped_count = len(group) - 1
        # Impacto de la historia, no de la copia representante: si las
        # copias del mejor género discrepan de signo, la pieza es
        # mixta (como en Noticias) y no encabeza como crítica por el
        # lado negativo de una sola copia.
        cluster_impact = _cluster_impact(group)
        if cluster_impact is not None:
            representative.impact_direction = cluster_impact
            if cluster_impact in ("mixed", "positive"):
                representative.effective_severity = _cap(
                    representative.effective_severity, "high")
        representatives.append(representative)

    result = sorted(representatives, key=sort_key)
    # Una crítica y tres accionables por empresa: el resto baja a
    # medium (sigue visible y agrupado, pero el badge cuenta una lista
    # de trabajo por empresa, no cada regla que disparó).
    seen_critical: set[object] = set()
    actionable_seen: dict[object, int] = {}
    for row in result:
        if row.stale_noise or row.effective_severity not in ("critical", "high") or not is_open(row, now):
            continue
        company = _company_key(row) or f"row:{row.id}"
        if row.effective_severity == "critical":
            if company in seen_critical:
                row.effective_severity = "high"
            else:
                seen_critical.add(company)
        if actionable_seen.get(company, 0) >= MAX_ACTIONABLE_PER_COMPANY:
            row.effective_severity = "medium"
        else:
            actionable_seen[company] = actionable_seen.get(company, 0) + 1
    for row in result:
        row.stale_noise = is_stale_noise(row, now)
    return sorted(result, key=sort_key)
