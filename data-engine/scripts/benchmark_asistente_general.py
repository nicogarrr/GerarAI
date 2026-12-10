"""Benchmark offline del carril «asistente: small talk + RAG general».

Corre EN PROCESO contra ``ChatService.answer`` con un proveedor simulado
(sin red, sin claves, sin base de datos real: SQLite en memoria). Mide, por
caso y por modo (proveedor OK / proveedor caído):

- ``model``/ruta que resolvió la pregunta y si llamó al LLM;
- latencia por llamada (mediana de N repeticiones, ``time.perf_counter``);
- fuga de inglés: marcadores de plantilla inglesa en una respuesta que debe
  ser en español;
- tono del degradado: en modo caído, una pregunta de charla casual NO debe
  recibir la negativa de datos «Te digo solo lo que tiene fuente…»;
- small talk sin LLM: saludos y cortesías nunca llaman al proveedor.

Uso (desde data-engine/):

    python scripts/benchmark_asistente_general.py --out /tmp/bench_base.json
    python scripts/benchmark_asistente_general.py --compare /tmp/bench_base.json

Sin ``--out`` imprime el resumen por pantalla. ``--compare`` imprime la tabla
antes/después a partir de un JSON guardado. Los números son siempre medidos,
nunca estimados.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import sys
import time
from pathlib import Path

DATA_ENGINE_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DATA_ENGINE_ROOT))

from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.llm import LLMResponse, Message, Usage  # noqa: E402
from app.models.entities import Base  # noqa: E402
from app.services.chat_service import ChatService  # noqa: E402

# Marcadores de plantilla inglesa: ninguno debe aparecer en una respuesta
# generada en español (modo por defecto, sin cabecera de idioma).
_EN_MARKERS = (
    "I can't", "I cannot", "I'll ", "I don", "Sorry", "Give me a",
    "Ask about", "No portfolio", "The model", "Please provide",
    "Based on the", "According to", "Something went wrong", "Try again",
)

# Negativa de datos, inaceptable como respuesta a charla casual degradada.
_DATA_REFUSAL = "Te digo solo lo que tiene fuente"

# (texto, clase esperada, etiqueta de caso)
# clases: smalltalk (sin LLM), local (glosario local), llm (general con
# modelo), casual (charla no financiera que en degradado no debe recibir la
# negativa de datos), empty (sin contenido alfanumérico: nunca LLM).
CASES: list[tuple[str, str, str]] = [
    ("hola", "smalltalk", "saludo"),
    ("buenas tardes", "smalltalk", "saludo"),
    ("¿¿hola??", "smalltalk", "saludo_marcas_dobles"),
    ("¡¡buenas!!", "smalltalk", "saludo_marcas_dobles"),
    ("HOLA", "smalltalk", "saludo_mayusculas"),
    ("gracias", "smalltalk", "agradecimiento"),
    ("muchas gracias", "smalltalk", "agradecimiento"),
    ("vale gracias", "smalltalk", "agradecimiento"),
    ("ok", "smalltalk", "ack"),
    ("perfecto", "smalltalk", "ack"),
    ("adios", "smalltalk", "despedida"),
    ("hasta luego", "smalltalk", "despedida"),
    ("nos vemos", "smalltalk", "despedida"),
    ("jajaja", "smalltalk", "risa"),
    ("jeje", "smalltalk", "risa"),
    ("👍", "smalltalk", "emoji"),
    ("✅", "smalltalk", "emoji"),
    ("ey!", "smalltalk", "saludo_coloquial"),
    ("hola que tal", "smalltalk", "saludo_compuesto"),
    ("holi", "smalltalk", "saludo_coloquial"),
    ("muy buenas", "smalltalk", "saludo_compuesto"),
    ("gracias de antemano", "smalltalk", "agradecimiento"),
    ("muchísimas gracias", "smalltalk", "agradecimiento"),
    ("mil gracias", "smalltalk", "agradecimiento"),
    ("te lo agradezco", "smalltalk", "agradecimiento"),
    ("recibido", "smalltalk", "ack"),
    ("nos vemos luego", "smalltalk", "despedida"),
    ("un saludo", "smalltalk", "despedida"),
    ("buen provecho", "smalltalk", "buenos_deseos"),
    ("que pases buen dia", "smalltalk", "buenos_deseos"),
    ("igualmente", "smalltalk", "buenos_deseos"),
    ("bueno", "smalltalk", "ack"),
    ("bueno vale", "smalltalk", "ack"),
    ("muchas gracias de antemano", "smalltalk", "agradecimiento"),
    ("ah vale", "smalltalk", "ack"),
    ("ah ok", "smalltalk", "ack"),
    ("pues gracias", "smalltalk", "agradecimiento"),
    ("venga gracias", "smalltalk", "agradecimiento"),
    ("venga", "smalltalk", "ack"),
    ("lo siento", "smalltalk", "disculpa"),
    ("perdona", "smalltalk", "disculpa"),
    ("perdón", "smalltalk", "disculpa"),
    ("disculpa", "smalltalk", "disculpa"),
    ("xd", "smalltalk", "risa"),
    ("exacto", "smalltalk", "ack"),
    ("correcto", "smalltalk", "ack"),
    ("claro", "smalltalk", "ack"),
    ("claro que si", "smalltalk", "ack"),
    ("eso es", "smalltalk", "ack"),
    ("ya esta", "smalltalk", "ack"),
    ("listo", "smalltalk", "ack"),
    ("lo siento mucho", "smalltalk", "disculpa"),
    ("lo siento muchísimo", "smalltalk", "disculpa"),
    ("pues nada", "smalltalk", "ack"),
    ("nada", "smalltalk", "ack"),
    ("nada nada", "smalltalk", "ack"),
    ("vale pues nada", "smalltalk", "ack"),
    ("bueno pues nada", "smalltalk", "ack"),
    ("pues nada gracias", "smalltalk", "agradecimiento"),
    ("oka", "smalltalk", "ack"),
    ("okaa", "smalltalk", "ack"),
    ("valee", "smalltalk", "ack"),
    ("gracias de verdad", "smalltalk", "agradecimiento"),
    ("mil gracias de verdad", "smalltalk", "agradecimiento"),
    ("gracias crack", "smalltalk", "agradecimiento"),
    ("gracias maquina", "smalltalk", "agradecimiento"),
    ("gracias tio", "smalltalk", "agradecimiento"),
    ("te doy las gracias", "smalltalk", "agradecimiento"),
    ("agradecido", "smalltalk", "agradecimiento"),
    ("gracias igual", "smalltalk", "agradecimiento"),
    ("te pasaste", "smalltalk", "elogio"),
    ("eres grande", "smalltalk", "elogio"),
    ("eres el mejor", "smalltalk", "elogio"),
    ("buen trabajo", "smalltalk", "elogio"),
    ("bien hecho", "smalltalk", "elogio"),
    ("me encanta", "smalltalk", "elogio"),
    ("me gusta", "smalltalk", "elogio"),
    ("me sirve", "smalltalk", "elogio"),
    ("me has ayudado mucho", "smalltalk", "elogio"),
    ("muy amable", "smalltalk", "elogio"),
    ("que amable", "smalltalk", "elogio"),
    ("eres un crack", "smalltalk", "elogio"),
    ("eres una maquina", "smalltalk", "elogio"),
    ("un abrazo", "smalltalk", "despedida"),
    ("un fuerte abrazo", "smalltalk", "despedida"),
    ("besos", "smalltalk", "despedida"),
    ("me voy", "smalltalk", "despedida"),
    ("cuidate", "smalltalk", "buenos_deseos"),
    ("que estes bien", "smalltalk", "buenos_deseos"),
    ("suerte", "smalltalk", "buenos_deseos"),
    ("buena suerte", "smalltalk", "buenos_deseos"),
    ("descansa", "smalltalk", "buenos_deseos"),
    ("a dormir", "smalltalk", "buenos_deseos"),
    ("me voy a dormir", "smalltalk", "despedida"),
    ("", "empty", "vacio"),
    ("   ", "empty", "espacios"),
    ("??", "empty", "solo_interrogantes"),
    ("...", "empty", "solo_puntos"),
    ("¡¿?!", "empty", "solo_marcas"),
    ("que es el PER", "local", "concepto"),
    ("que es un ETF", "local", "concepto"),
    ("explica el interes compuesto", "local", "concepto"),
    ("que es el ROA", "local", "concepto"),
    ("que es el VAN", "local", "concepto"),
    ("que es la TAE", "local", "concepto"),
    ("que es el free cash flow", "local", "concepto"),
    ("que es el opex", "local", "concepto"),
    ("que es el working capital", "local", "concepto"),
    ("que es la rentabilidad por dividendo", "local", "concepto"),
    ("que es el payout", "local", "concepto"),
    ("que es el goodwill", "local", "concepto"),
    ("que es el EBIT", "local", "concepto"),
    ("diferencia entre EBIT y EBITDA", "local", "concepto_compuesto"),
    ("diferencia entre deuda neta y deuda bruta", "local", "concepto_compuesto"),
    ("diferencia entre ETF y fondo", "local", "concepto_compuesto"),
    ("que es el margen neto", "local", "concepto"),
    ("que es un market cap", "local", "concepto"),
    ("que es la cotizacion", "local", "concepto"),
    ("que es shortear", "local", "concepto"),
    ("que es el beta de una accion", "local", "concepto"),
    ("que es el PEG", "local", "concepto"),
    ("que es el NAV", "local", "concepto"),
    ("que es una OPV", "local", "concepto"),
    ("que es una IPO", "local", "concepto"),
    ("que es un ADR", "local", "concepto"),
    ("que es una accion preferente", "local", "concepto"),
    ("que es la plusvalia", "local", "concepto"),
    ("que es la minusvalia", "local", "concepto"),
    ("que es un dividendo a cuenta", "local", "concepto"),
    ("que es el scrip dividend", "local", "concepto"),
    ("que es un ETF sintetico", "local", "concepto"),
    ("que es la replica fisica", "local", "concepto"),
    ("que es el tracking error", "local", "concepto"),
    ("que es el TER de un fondo", "local", "concepto"),
    ("que es un fondo indexado", "local", "concepto"),
    ("que es la gestion pasiva", "local", "concepto"),
    ("que es la gestion activa", "local", "concepto"),
    ("que es el punto basico", "local", "concepto"),
    ("que es la duration de un bono", "local", "concepto"),
    ("que es el cupon de un bono", "local", "concepto"),
    ("que es la TIR de un bono", "local", "concepto"),
    ("que es un bono basura", "local", "concepto"),
    ("que es el rating crediticio", "local", "concepto"),
    ("que es un default", "local", "concepto"),
    ("que es la quiebra", "local", "concepto"),
    # Oleada 3 (10-dic-2026): operativa, derivados, fondos e identificadores.
    # Antes de la oleada estos 40 caian al LLM (39) o al ticker desconocido
    # (ISIN); ahora son definiciones locales revisadas.
    ("que es la comision de gestion", "local", "concepto"),
    ("que es el vencimiento de un bono", "local", "concepto"),
    ("que es el EV/EBITDA", "local", "concepto"),
    ("que es el P/FCF", "local", "concepto"),
    ("que es la rentabilidad total", "local", "concepto"),
    ("que es el coste medio", "local", "concepto"),
    ("que es una orden limitada", "local", "concepto"),
    ("que es una orden de mercado", "local", "concepto"),
    ("que es un dividendo extraordinario", "local", "concepto"),
    ("que es una ampliacion de capital", "local", "concepto"),
    ("que es un split", "local", "concepto"),
    ("que es un desdoblaje de acciones", "local", "concepto"),
    ("que es una OPA", "local", "concepto"),
    ("que es el PER adelantado", "local", "concepto"),
    ("que es el forward PER", "local", "concepto"),
    ("que es el valor en libros", "local", "concepto"),
    ("que es una blue chip", "local", "concepto"),
    ("que es una small cap", "local", "concepto"),
    ("que es una large cap", "local", "concepto"),
    ("que es la fecha ex-dividendo", "local", "concepto"),
    ("que es el ex-dividendo", "local", "concepto"),
    ("que es un indice de referencia", "local", "concepto"),
    ("que es una gestora", "local", "concepto"),
    ("que es un depositario", "local", "concepto"),
    ("que es un traspaso de fondos", "local", "concepto"),
    ("que es el ISIN", "local", "concepto"),
    ("que es un ticker", "local", "concepto"),
    ("que es el spread", "local", "concepto"),
    ("que es la horquilla", "local", "concepto"),
    ("que es el volumen de negociacion", "local", "concepto"),
    ("que es una opcion call", "local", "concepto"),
    ("que es una opcion put", "local", "concepto"),
    ("que es un futuro financiero", "local", "concepto"),
    ("que es un stop loss", "local", "concepto"),
    ("que es un take profit", "local", "concepto"),
    ("que es una llamada de margen", "local", "concepto"),
    ("que es un margin call", "local", "concepto"),
    ("diferencia entre call y put", "local", "concepto_compuesto"),
    ("diferencia entre orden limitada y orden de mercado", "local", "concepto_compuesto"),
    ("diferencia entre split y ampliacion de capital", "local", "concepto_compuesto"),
    # Oleada 4 (10-dic-2026): comisiones/custodia de fondos, subastas y
    # liquidacion, deuda y analisis. Antes: 42 de estos 42 caian al LLM.
    ("que es la comision de suscripcion", "local", "concepto"),
    ("que es la comision de reembolso", "local", "concepto"),
    ("que es la comision de custodia", "local", "concepto"),
    ("que es el canon de bolsa", "local", "concepto"),
    ("que es la custodia de valores", "local", "concepto"),
    ("que es una cuenta de valores", "local", "concepto"),
    ("que es la volatilidad historica", "local", "concepto"),
    ("que es la correlacion entre activos", "local", "concepto"),
    ("que es una cobertura", "local", "concepto"),
    ("que es un hedge", "local", "concepto"),
    ("que es el colateral", "local", "concepto"),
    ("que es el mercado primario", "local", "concepto"),
    ("que es el mercado secundario", "local", "concepto"),
    ("que es una salida a bolsa", "local", "concepto"),
    ("que es un market maker", "local", "concepto"),
    ("que es la subasta de apertura", "local", "concepto"),
    ("que es la subasta de cierre", "local", "concepto"),
    ("que es la liquidacion de una operacion", "local", "concepto"),
    ("que es el cupon corrido", "local", "concepto"),
    ("que es un bono cupon cero", "local", "concepto"),
    ("que es un bono convertible", "local", "concepto"),
    ("que es un pagare de empresa", "local", "concepto"),
    ("que es un repo", "local", "concepto"),
    ("que es una cedula hipotecaria", "local", "concepto"),
    ("que es la deuda subordinada", "local", "concepto"),
    ("que es la deuda senior", "local", "concepto"),
    ("que es el derecho de suscripcion preferente", "local", "concepto"),
    ("que es un contra split", "local", "concepto"),
    ("que es un reverse split", "local", "concepto"),
    ("que es una consolidacion de acciones", "local", "concepto"),
    ("que es el free float", "local", "concepto"),
    ("que es el guidance de una empresa", "local", "concepto"),
    ("que es el consenso de analistas", "local", "concepto"),
    ("que es el precio objetivo", "local", "concepto"),
    ("que es una recomendacion de analista", "local", "concepto"),
    ("que es el momentum", "local", "concepto"),
    ("que es el estilo value", "local", "concepto"),
    ("que es el estilo growth", "local", "concepto"),
    ("que es el smart beta", "local", "concepto"),
    ("que es el rebalanceo de un indice", "local", "concepto"),
    ("diferencia entre mercado primario y secundario", "local", "concepto_compuesto"),
    ("diferencia entre deuda senior y subordinada", "local", "concepto_compuesto"),
    ("diferencia entre bono cupon cero y bono con cupon", "local", "concepto_compuesto"),
    # Oleada 5 (10-dic-2026): renta fija/variable, riesgos, indices, ratios, valoracion.
    ("que es la amortizacion de deuda", "local", "concepto"),
    ("que es la prima de emision", "local", "concepto"),
    ("que son las cuentas anuales", "local", "concepto"),
    ("que es el EBITDA ajustado", "local", "concepto"),
    ("que es el rating soberano", "local", "concepto"),
    ("que es el tipo nominal", "local", "concepto"),
    ("que es la TAE de un deposito", "local", "concepto"),
    ("que es un deposito a plazo", "local", "concepto"),
    ("que es un plan de pensiones", "local", "concepto"),
    ("que es el IBEX 35", "local", "concepto"),
    ("que es el S&P 500", "local", "concepto"),
    ("que es el Nasdaq 100", "local", "concepto"),
    ("que es el MSCI World", "local", "concepto"),
    ("que es la renta fija", "local", "concepto"),
    ("que es la renta variable", "local", "concepto"),
    ("que es el riesgo de credito", "local", "concepto"),
    ("que es el riesgo divisa", "local", "concepto"),
    ("que es el riesgo de liquidez", "local", "concepto"),
    ("que es el ratio de Sharpe", "local", "concepto"),
    ("que es el drawdown", "local", "concepto"),
    ("que es la desviacion tipica", "local", "concepto"),
    ("que es el beneficio operativo", "local", "concepto"),
    ("que es el margen bruto", "local", "concepto"),
    ("que es la cobertura de intereses", "local", "concepto"),
    ("que es el ratio de deuda sobre EBITDA", "local", "concepto"),
    ("que es el ROCE", "local", "concepto"),
    ("que es la rotacion de inventario", "local", "concepto"),
    ("que es el periodo medio de cobro", "local", "concepto"),
    ("que es el fondo de maniobra", "local", "concepto"),
    ("que es el cash burn", "local", "concepto"),
    ("que es el runway", "local", "concepto"),
    ("que es un unicornio", "local", "concepto"),
    ("que es un ETF apalancado", "local", "concepto"),
    ("que es la inversion en valor", "local", "concepto"),
    ("que es el value investing", "local", "concepto"),
    ("que es el DCF", "local", "concepto"),
    ("que es el descuento de flujos", "local", "concepto"),
    ("que es el multiplo de valoracion", "local", "concepto"),
    ("diferencia entre renta fija y renta variable", "local", "concepto_compuesto"),
    ("diferencia entre TIR y TAE", "local", "concepto_compuesto"),
    # Oleada 6 (10-dic-2026): siglas (SPAC/REIT/SOCIMI/CAPE), riesgos, macro, conducta.
    ("que es una SPAC", "local", "concepto"),
    ("que es un REIT", "local", "concepto"),
    ("que es una SOCIMI", "local", "concepto"),
    ("que es el riesgo de mercado", "local", "concepto"),
    ("que es el riesgo sistematico", "local", "concepto"),
    ("que es el riesgo especifico", "local", "concepto"),
    ("que es el alfa", "local", "concepto"),
    ("que es el ratio de Sortino", "local", "concepto"),
    ("que es la frontera eficiente", "local", "concepto"),
    ("que es la asignacion de activos", "local", "concepto"),
    ("que es el rebalanceo de cartera", "local", "concepto"),
    ("que es un mercado alcista", "local", "concepto"),
    ("que es un mercado bajista", "local", "concepto"),
    ("que es una burbuja", "local", "concepto"),
    ("que es una correccion de mercado", "local", "concepto"),
    ("que es la recesion", "local", "concepto"),
    ("que es el PIB", "local", "concepto"),
    ("que es el IPC", "local", "concepto"),
    ("que es el QE", "local", "concepto"),
    ("que es la politica monetaria", "local", "concepto"),
    ("que es la politica fiscal", "local", "concepto"),
    ("que es el deficit publico", "local", "concepto"),
    ("que es la deuda publica", "local", "concepto"),
    ("que es el stock picking", "local", "concepto"),
    ("que es el market timing", "local", "concepto"),
    ("que es el sesgo de confirmacion", "local", "concepto"),
    ("que es el efecto manada", "local", "concepto"),
    ("que es el aportacion periodica", "local", "concepto"),
    ("que es el interes real", "local", "concepto"),
    ("que es el PER de Shiller", "local", "concepto"),
    ("que es el CAPE", "local", "concepto"),
    ("que es un fondo de fondos", "local", "concepto"),
    ("que es un fondo monetario", "local", "concepto"),
    ("que es un fondo de renta fija", "local", "concepto"),
    ("diferencia entre riesgo sistematico y especifico", "local", "concepto_compuesto"),
    # Oleada 6: formas plurales y variantes de alias (pin auditor #7570).
    ("que es el reits", "local", "concepto"),
    ("que es el socimis", "local", "concepto"),
    ("que es el spacs", "local", "concepto"),
    ("que es el per de shiller", "local", "concepto"),
    ("que es el shiller pe", "local", "concepto"),
    ("que es el per ajustado ciclicamente", "local", "concepto"),
    ("que es el riesgo de tipos", "local", "concepto"),
    ("que es el sistematico", "local", "concepto"),
    ("que es el especifico", "local", "concepto"),
    ("que es el riesgo no sistematico", "local", "concepto"),
    ("que es el riesgo idiosincratico", "local", "concepto"),
    ("que es el sortino", "local", "concepto"),
    ("que es el ratio sortino", "local", "concepto"),
    ("que es el frontera de eficiencia", "local", "concepto"),
    ("que es el asset allocation", "local", "concepto"),
    ("que es el rebalanceo", "local", "concepto"),
    ("que es el rebalancear la cartera", "local", "concepto"),
    ("que es el bull market", "local", "concepto"),
    ("que es el bear market", "local", "concepto"),
    ("que es el mercado a la baja", "local", "concepto"),
    ("que es el correccion", "local", "concepto"),
    ("que es el bubble", "local", "concepto"),
    ("que es el recesion economica", "local", "concepto"),
    ("que es el producto interior bruto", "local", "concepto"),
    ("que es el gdp", "local", "concepto"),
    ("que es el indice de precios de consumo", "local", "concepto"),
    ("que es el cpi", "local", "concepto"),
    ("que es el quantitative easing", "local", "concepto"),
    ("que es el expansion cuantitativa", "local", "concepto"),
    ("que es el deficit fiscal", "local", "concepto"),
    ("que es el deficit", "local", "concepto"),
    ("que es el cronometrar el mercado", "local", "concepto"),
    ("que es el confirmation bias", "local", "concepto"),
    ("que es el efecto rebano", "local", "concepto"),
    ("que es el herd behavior", "local", "concepto"),
    ("que es el aportaciones periodicas", "local", "concepto"),
    ("que es el aportacion mensual", "local", "concepto"),
    ("que es el tipo de interes real", "local", "concepto"),
    ("que es el fondos de fondos", "local", "concepto"),
    ("que es el fondos monetarios", "local", "concepto"),
    ("que es el fondos de renta fija", "local", "concepto"),
    ("cuentame un chiste", "casual", "casual"),
    ("buen finde", "casual", "casual"),
    ("feliz navidad", "casual", "casual"),
    ("recomiendame un libro", "casual", "casual"),
    ("ayuda", "casual", "casual"),
    ("que tiempo hace", "casq", "casual_con_pregunta"),
    ("como va todo", "casq", "casual_con_pregunta"),
    ("meta tesis?", "llm", "general"),
    ("diferencia entre accion y bono", "llm", "general"),
    ("eso es todo", "smalltalk", "cortesia_oleada5"),
    ("nada mas", "smalltalk", "cortesia_oleada5"),
    ("solo era eso", "smalltalk", "cortesia_oleada5"),
    ("por supuesto", "smalltalk", "cortesia_oleada5"),
    ("sin problema", "smalltalk", "cortesia_oleada5"),
    ("no pasa nada", "smalltalk", "cortesia_oleada5"),
    ("tranquilo", "smalltalk", "cortesia_oleada5"),
    ("un placer", "smalltalk", "cortesia_oleada5"),
    ("encantado", "smalltalk", "cortesia_oleada5"),
    ("lo mismo digo", "smalltalk", "cortesia_oleada5"),
    ("igual para ti", "smalltalk", "cortesia_oleada5"),
    ("gracias a ti", "smalltalk", "cortesia_oleada5"),
    ("gracias por todo", "smalltalk", "cortesia_oleada5"),
    ("gracias por tu paciencia", "smalltalk", "cortesia_oleada5"),
    ("hasta la proxima", "smalltalk", "cortesia_oleada5"),
    ("chau", "smalltalk", "cortesia_oleada5"),
    ("hola de nuevo", "smalltalk", "cortesia_oleada5"),
    ("hola otra vez", "smalltalk", "cortesia_oleada5"),
    ("perdona la tardanza", "smalltalk", "cortesia_oleada5"),
    ("disculpa las molestias", "smalltalk", "cortesia_oleada5"),
    ("que es el dividendo bruto", "local", "concepto_oleada7"),
    ("que es el dividendo neto", "local", "concepto_oleada7"),
    ("que es la retencion de dividendos", "local", "concepto_oleada7"),
    ("que es la doble imposicion", "local", "concepto_oleada7"),
    ("que es la reinversion de dividendos", "local", "concepto_oleada7"),
    ("que son los aristocratas del dividendo", "local", "concepto_oleada7"),
    ("que es el yield on cost", "local", "concepto_oleada7"),
    ("que es la convexidad", "local", "concepto_oleada7"),
    ("que es el spread de credito", "local", "concepto_oleada7"),
    ("que son las participaciones preferentes", "local", "concepto_oleada7"),
    ("que es un warrant", "local", "concepto_oleada7"),
    ("que es el strike", "local", "concepto_oleada7"),
    ("que es la prima de una opcion", "local", "concepto_oleada7"),
    ("que es el contango", "local", "concepto_oleada7"),
    ("que es el backwardation", "local", "concepto_oleada7"),
    ("que es el margen de garantia", "local", "concepto_oleada7"),
    ("que es el spread bid ask", "local", "concepto_oleada7"),
    ("que es un dark pool", "local", "concepto_oleada7"),
    ("que es la regla del 72", "local", "concepto_oleada7"),
    ("que es la inflacion subyacente", "local", "concepto_oleada7"),
    ("que es el EPS diluido", "local", "concepto_oleada7"),
    ("que es el ratio de endeudamiento", "local", "concepto_oleada7"),
    ("que es la estanflacion", "local", "concepto_oleada7"),
    ("que es el efecto riqueza", "local", "concepto_oleada7"),
    ("que es la duracion de un bono", "local", "concepto_oleada7"),
    ("que es el book value", "local", "concepto_oleada7"),
    ("que es el ratio PEG", "local", "concepto_oleada7"),
    ("que es un bono high yield", "local", "concepto_oleada7"),
    ("que es la ventaja competitiva", "local", "concepto_oleada7"),
    ("que es el ratio de cobertura de intereses", "local", "concepto_oleada7"),
    ("que es el flujo de caja operativo", "local", "concepto_oleada8"),
    ("que es la rotacion de inventarios", "local", "concepto_oleada8"),
    ("que es el apalancamiento operativo", "local", "concepto_oleada8"),
    ("que es la volatilidad implicita", "local", "concepto_oleada8"),
    ("que es el VIX", "local", "concepto_oleada8"),
    ("que es el value at risk", "local", "concepto_oleada8"),
    ("que es el ratio de Calmar", "local", "concepto_oleada8"),
    ("que es el factor momentum", "local", "concepto_oleada8"),
    ("que es las acciones de crecimiento", "local", "concepto_oleada8"),
    ("que es las acciones de valor", "local", "concepto_oleada8"),
    ("que es las acciones cíclicas", "local", "concepto_oleada8"),
    ("que es las acciones defensivas", "local", "concepto_oleada8"),
    ("que es el bono verde", "local", "concepto_oleada8"),
    ("que es la inversion ESG", "local", "concepto_oleada8"),
    ("que es el private equity", "local", "concepto_oleada8"),
    ("que es el venture capital", "local", "concepto_oleada8"),
    ("que es el lock-up", "local", "concepto_oleada8"),
    ("que es el stock split inverso", "local", "concepto_oleada8"),
    ("que es la fusion", "local", "concepto_oleada8"),
    ("que es el LBO", "local", "concepto_oleada8"),
    ("que es el dividendo en especie", "local", "concepto_oleada8"),
    ("que es el concurso de acreedores", "local", "concepto_oleada8"),
    ("que es el covenant", "local", "concepto_oleada8"),
    ("que es el bono soberano", "local", "concepto_oleada8"),
    ("que es el bund", "local", "concepto_oleada8"),
    ("que es el tipo de cambio", "local", "concepto_oleada8"),
    ("que es la paridad de poder adquisitivo", "local", "concepto_oleada8"),
    ("que es el carry trade", "local", "concepto_oleada8"),
    ("que es la balanza comercial", "local", "concepto_oleada8"),
    ("que es el deficit por cuenta corriente", "local", "concepto_oleada8"),
    ("que es la reserva federal", "local", "concepto_oleada8"),
    ("que es el tipo de facilidad de deposito", "local", "concepto_oleada8"),
    ("que es la base monetaria", "local", "concepto_oleada8"),
    ("que es la oferta monetaria M2", "local", "concepto_oleada8"),
    ("que es la curva de Phillips", "local", "concepto_oleada8"),
    ("que es el multiplicador fiscal", "local", "concepto_oleada8"),
    ("que es la hiperinflacion", "local", "concepto_oleada8"),
    ("que es el patron oro", "local", "concepto_oleada8"),
    ("que es la divisa refugio", "local", "concepto_oleada8"),
    ("que es las materias primas", "local", "concepto_oleada8"),
    ("que es una stablecoin", "local", "concepto_oleada8"),
    ("que es la blockchain", "local", "concepto_oleada8"),
    ("que es el fondo de emergencia", "local", "concepto_oleada8"),
    ("que es la tasa de ahorro", "local", "concepto_oleada8"),
    ("que es el TIN", "local", "concepto_oleada8"),
    ("que es la hipoteca variable", "local", "concepto_oleada8"),
    ("que es la amortizacion anticipada", "local", "concepto_oleada8"),
    ("que es el fondo de pensiones", "local", "concepto_oleada8"),
    ("que es el robo advisor", "local", "concepto_oleada8"),
    ("gracias por responder", "smalltalk", "cortesia_oleada6"),
    ("te lo agradezco mucho", "smalltalk", "cortesia_oleada6"),
    ("muy agradecido", "smalltalk", "cortesia_oleada6"),
    ("gracias de corazon", "smalltalk", "cortesia_oleada6"),
    ("muy bien", "smalltalk", "cortesia_oleada6"),
    ("de lujo", "smalltalk", "cortesia_oleada6"),
    ("brutal", "smalltalk", "cortesia_oleada6"),
    ("espectacular", "smalltalk", "cortesia_oleada6"),
    ("que bien", "smalltalk", "cortesia_oleada6"),
    ("me parece bien", "smalltalk", "cortesia_oleada6"),
    ("me parece perfecto", "smalltalk", "cortesia_oleada6"),
    ("todo claro", "smalltalk", "cortesia_oleada6"),
    ("queda claro", "smalltalk", "cortesia_oleada6"),
    ("ya veo", "smalltalk", "cortesia_oleada6"),
    ("ya entiendo", "smalltalk", "cortesia_oleada6"),
    ("comprendo", "smalltalk", "cortesia_oleada6"),
    ("anotado", "smalltalk", "cortesia_oleada6"),
    ("sounds good", "smalltalk", "cortesia_oleada6"),
    ("got it", "smalltalk", "cortesia_oleada6"),
    ("cool", "smalltalk", "cortesia_oleada6"),
    ("que descanses", "smalltalk", "cortesia_oleada6"),
    ("dulces sueños", "smalltalk", "cortesia_oleada6"),
    ("cuidate mucho", "smalltalk", "cortesia_oleada6"),
    ("que tengas buen dia", "smalltalk", "cortesia_oleada6"),
    ("nos hablamos", "smalltalk", "cortesia_oleada6"),
    ("hablamos", "smalltalk", "cortesia_oleada6"),
    ("que es el analisis tecnico", "local", "concepto_oleada9"),
    ("que es el analisis fundamental", "local", "concepto_oleada9"),
    ("que es una media movil", "local", "concepto_oleada9"),
    ("que es el RSI", "local", "concepto_oleada9"),
    ("que es el MACD", "local", "concepto_oleada9"),
    ("que es las bandas de Bollinger", "local", "concepto_oleada9"),
    ("que es un gap", "local", "concepto_oleada9"),
    ("que es una vela japonesa", "local", "concepto_oleada9"),
    ("que es el doble techo", "local", "concepto_oleada9"),
    ("que es la ruptura", "local", "concepto_oleada9"),
    ("que es el pullback", "local", "concepto_oleada9"),
    ("que es el day trading", "local", "concepto_oleada9"),
    ("que es el swing trading", "local", "concepto_oleada9"),
    ("que es el trading algoritmico", "local", "concepto_oleada9"),
    ("que es el trading de alta frecuencia", "local", "concepto_oleada9"),
    ("que es el arbitraje", "local", "concepto_oleada9"),
    ("que es el hedge fund", "local", "concepto_oleada9"),
    ("que es un fondo mixto", "local", "concepto_oleada9"),
    ("que es la comision de exito", "local", "concepto_oleada9"),
    ("que es el CFD", "local", "concepto_oleada9"),
    ("que es la orden stop", "local", "concepto_oleada9"),
    ("que es la orden stop limit", "local", "concepto_oleada9"),
    ("que es la orden OCO", "local", "concepto_oleada9"),
    ("que es la orden trailing stop", "local", "concepto_oleada9"),
    ("que es una orden GTC", "local", "concepto_oleada9"),
    ("que es el premarket", "local", "concepto_oleada9"),
    ("que es el circuit breaker", "local", "concepto_oleada9"),
    ("que es el indice equiponderado", "local", "concepto_oleada9"),
    ("que es el alfa de Jensen", "local", "concepto_oleada9"),
    ("que es el ratio de informacion", "local", "concepto_oleada9"),
    ("que es el ratio de Treynor", "local", "concepto_oleada9"),
    ("que es la varianza", "local", "concepto_oleada9"),
    ("que es el riesgo de concentracion", "local", "concepto_oleada9"),
    ("que es el riesgo de reinversion", "local", "concepto_oleada9"),
    ("que es el riesgo de inflacion", "local", "concepto_oleada9"),
    ("que es el riesgo pais", "local", "concepto_oleada9"),
    ("que es el riesgo regulatorio", "local", "concepto_oleada9"),
    ("que es el cisne negro", "local", "concepto_oleada9"),
    ("que es el sesgo de anclaje", "local", "concepto_oleada9"),
    ("que es la aversion a las perdidas", "local", "concepto_oleada9"),
    ("que es el efecto disposicion", "local", "concepto_oleada9"),
    ("que es el sesgo de supervivencia", "local", "concepto_oleada9"),
    ("que es el sesgo de recencia", "local", "concepto_oleada9"),
    ("que es el exceso de confianza", "local", "concepto_oleada9"),
    ("que es la contabilidad mental", "local", "concepto_oleada9"),
    ("que es el coste hundido", "local", "concepto_oleada9"),
    ("que es el valor temporal del dinero", "local", "concepto_oleada9"),
    ("que es la tasa de descuento", "local", "concepto_oleada9"),
    ("que es el modelo de Gordon", "local", "concepto_oleada9"),
    ("que es el valor terminal", "local", "concepto_oleada9"),
    ("que es el precio sobre ventas", "local", "concepto_oleada9"),
    ("que es el precio sobre valor contable", "local", "concepto_oleada9"),
    ("que es la rentabilidad por beneficios", "local", "concepto_oleada9"),
    ("que es el ratio de liquidez", "local", "concepto_oleada9"),
    ("que es el test acido", "local", "concepto_oleada9"),
    ("que es el ratio de solvencia", "local", "concepto_oleada9"),
    ("que es el valor actual neto", "local", "concepto_oleada9"),
    ("que es el flujo de caja descontado", "local", "concepto_oleada9"),
    ("que es el coste del capital", "local", "concepto_oleada9"),
    ("que es el FOMO", "local", "concepto_oleada9"),
    ("que es un DRIP", "local", "concepto_oleada9"),
    ("que es el PIAS", "local", "concepto_oleada9"),
    ("que es una SICAV", "local", "concepto_oleada9"),
    ("que es el soporte y la resistencia", "local", "concepto_oleada9"),
    ("que es la velocidad del dinero", "local", "concepto_oleada10"),
    ("que es la ley de Okun", "local", "concepto_oleada10"),
    ("que es la serie A", "local", "concepto_oleada10"),
    ("que es el capital semilla", "local", "concepto_oleada10"),
    ("que es la inversion de impacto", "local", "concepto_oleada10"),
    ("que es el crowdfunding inmobiliario", "local", "concepto_oleada10"),
    ("que es un plan de ahorro", "local", "concepto_oleada10"),
    ("que es la cuenta ahorro", "local", "concepto_oleada10"),
    ("que es una tendencia alcista", "local", "concepto_oleada10"),
    ("que es la cobertura con futuros", "local", "concepto_oleada10"),
    ("que es un fondo garantizado", "local", "concepto_oleada10"),
    ("que es el patrimonio neto de un fondo", "local", "concepto_oleada10"),
    ("que es el spread de un CFD", "local", "concepto_oleada10"),
    ("que es el trading con margen", "local", "concepto_oleada10"),
    ("que es el horario de mercado", "local", "concepto_oleada10"),
    ("que es el fixing", "local", "concepto_oleada10"),
    ("que es el indice ponderado por capitalizacion", "local", "concepto_oleada10"),
    ("que es el drawdown maximo", "local", "concepto_oleada10"),
    ("que es la renta vitalicia", "local", "concepto_oleada10"),
    ("que es la renta temporal", "local", "concepto_oleada10"),
    ("que es un deposito a plazo fijo", "local", "concepto_oleada10"),
    ("que es la regla del 4 por ciento", "local", "concepto_oleada10"),
    ("que es la plusvalia latente", "local", "concepto_oleada10"),
    ("que es la fiscalidad de los dividendos", "local", "concepto_oleada10"),
    ("que es el impuesto de sociedades", "local", "concepto_oleada10"),
    ("que es la ampliacion de capital liberada", "local", "concepto_oleada10"),
    ("que es los derechos de suscripcion", "local", "concepto_oleada10"),
    ("que es la reduccion de capital", "local", "concepto_oleada10"),
    ("que es la capitalizacion de mercado", "local", "concepto_oleada10"),
    ("que es la mid cap", "local", "concepto_oleada10"),
    ("que es el valor refugio", "local", "concepto_oleada10"),
    ("que es el oro como refugio", "local", "concepto_oleada10"),
    ("que es el interes compuesto a largo plazo", "local", "concepto_oleada10"),
    ("que es el efecto bola de nieve", "local", "concepto_oleada10"),
    ("que es la media movil de 200 sesiones", "local", "concepto_oleada10"),
    ("que es el cruce dorado", "local", "concepto_oleada10"),
    ("que es la cruz de la muerte", "local", "concepto_oleada10"),
    ("que es el ratio put call", "local", "concepto_oleada10"),
    ("que es el vencimiento de una opcion", "local", "concepto_oleada10"),
    ("que es cubrir con opciones", "local", "concepto_oleada10"),
    ("que es el collar", "local", "concepto_oleada10"),
    ("que es el covered call", "local", "concepto_oleada10"),
    ("que es el protective put", "local", "concepto_oleada10"),
    ("que es el big mac index", "local", "concepto_oleada10"),
    ("que es la curva de Laffer", "local", "concepto_oleada10"),
    ("que es la trampa de liquidez", "local", "concepto_oleada10"),
    ("que es el multiplicador monetario", "local", "concepto_oleada10"),
    ("que es el agregado M1", "local", "concepto_oleada10"),
    ("que es el agregado M3", "local", "concepto_oleada10"),
    ("que es la tasa de paro", "local", "concepto_oleada10"),
    ("que es la tasa de actividad", "local", "concepto_oleada10"),
    ("que es la ULC", "local", "concepto_oleada10"),
    ("que es los costes laborales unitarios", "local", "concepto_oleada10"),
    ("que es la productividad", "local", "concepto_oleada10"),
    ("que es el output gap", "local", "concepto_oleada10"),
    ("que es la brecha de produccion", "local", "concepto_oleada10"),
    ("que es el superavit por contabilidad", "local", "concepto_oleada10"),
    ("que es el superavit primario", "local", "concepto_oleada10"),
    ("que es la regla de oro presupuestaria", "local", "concepto_oleada10"),
    ("que es el techo de deuda", "local", "concepto_oleada10"),
    ("que es el default tecnico", "local", "concepto_oleada10"),
    ("que es la reestructuracion de deuda", "local", "concepto_oleada10"),
    ("que es el quitaje de deuda", "local", "concepto_oleada10"),
    ("que es el vulture fund", "local", "concepto_oleada10"),
    ("que es el flujo de fondos", "local", "concepto_oleada10"),
    ("que es el hot money", "local", "concepto_oleada10"),
    ("que es la fuga de capitales", "local", "concepto_oleada10"),
    ("que es los controles de capital", "local", "concepto_oleada10"),
    ("que es la dolarizacion", "local", "concepto_oleada10"),
    ("que es el currency board", "local", "concepto_oleada10"),
    ("que es la paridad fija", "local", "concepto_oleada10"),
    ("que es la serpiente monetaria", "local", "concepto_oleada10"),
    ("que es la moneda fuerte", "local", "concepto_oleada10"),
    ("que es la moneda debil", "local", "concepto_oleada10"),
    ("que es el beneficio bruto", "local", "concepto_oleada11"),
    ("que es el beneficio neto", "local", "concepto_oleada11"),
    ("que es el crecimiento organico", "local", "concepto_oleada11"),
    ("que es el deterioro del goodwill", "local", "concepto_oleada11"),
    ("que es las acciones en circulacion", "local", "concepto_oleada11"),
    ("que es las acciones diluidas", "local", "concepto_oleada11"),
    ("que es la escision", "local", "concepto_oleada11"),
    ("que es una adquisicion", "local", "concepto_oleada11"),
    ("que es una OPA hostil", "local", "concepto_oleada11"),
    ("que es la pildora venenosa", "local", "concepto_oleada11"),
    ("que es un inversor activista", "local", "concepto_oleada11"),
    ("que es un business angel", "local", "concepto_oleada11"),
    ("que es la deuda mezzanine", "local", "concepto_oleada11"),
    ("que es la due diligence", "local", "concepto_oleada11"),
    ("que es la caja neta", "local", "concepto_oleada11"),
    ("que es las provisiones", "local", "concepto_oleada11"),
    ("que es una provision", "local", "concepto_oleada11"),
    ("que es la tasa de abandono", "local", "concepto_oleada11"),
    ("que es el churn", "local", "concepto_oleada11"),
    ("que es el ARR", "local", "concepto_oleada11"),
    ("que es el MRR", "local", "concepto_oleada11"),
    ("que es el LTV", "local", "concepto_oleada11"),
    ("que es el CAC", "local", "concepto_oleada11"),
    ("que es el burn rate", "local", "concepto_oleada11"),
    ("que es las unit economics", "local", "concepto_oleada11"),
    ("que es el punto de equilibrio", "local", "concepto_oleada11"),
    ("que es las economias de escala", "local", "concepto_oleada11"),
    ("que es las barreras de entrada", "local", "concepto_oleada11"),
    ("que es la estacionalidad", "local", "concepto_oleada11"),
    ("que es la expansion economica", "local", "concepto_oleada11"),
    ("que es el soft landing", "local", "concepto_oleada11"),
    ("que es el aterrizaje suave", "local", "concepto_oleada11"),
    ("que es la reflacion", "local", "concepto_oleada11"),
    ("que es la desinflacion", "local", "concepto_oleada11"),
    ("que es el dinero helicoptero", "local", "concepto_oleada11"),
    ("que es el taper tantrum", "local", "concepto_oleada11"),
    ("que es el QT", "local", "concepto_oleada11"),
    ("que es el forward guidance", "local", "concepto_oleada11"),
    ("que es el dot plot", "local", "concepto_oleada11"),
    ("que es el tipo de interes neutral", "local", "concepto_oleada11"),
    ("que es la prima de plazo", "local", "concepto_oleada11"),
    ("que es la prima de liquidez", "local", "concepto_oleada11"),
    ("que es el eurodolar", "local", "concepto_oleada11"),
    ("que es un swap de tipos", "local", "concepto_oleada11"),
    ("que es un CDS", "local", "concepto_oleada11"),
    ("que es la titulizacion", "local", "concepto_oleada11"),
    ("que es un MBS", "local", "concepto_oleada11"),
    ("que es un ABS", "local", "concepto_oleada11"),
    ("que es un CLO", "local", "concepto_oleada11"),
    ("que es un acuerdo de recompra", "local", "concepto_oleada11"),
    ("que es el haircut", "local", "concepto_oleada11"),
    ("que es el margen inicial", "local", "concepto_oleada11"),
    ("que es el margen de variacion", "local", "concepto_oleada11"),
    ("que es la camara de compensacion", "local", "concepto_oleada11"),
    ("que es el short interest", "local", "concepto_oleada11"),
    ("que es el interes corto", "local", "concepto_oleada11"),
    ("que es un short squeeze", "local", "concepto_oleada11"),
    ("que es un gamma squeeze", "local", "concepto_oleada11"),
    ("que es el vencimiento cuadruple", "local", "concepto_oleada11"),
    ("que es el triple witching", "local", "concepto_oleada11"),
    ("que es el ajuste de free float", "local", "concepto_oleada11"),
    ("que es un GDR", "local", "concepto_oleada11"),
    ("que es un ETF inverso", "local", "concepto_oleada11"),
    ("que es un ETN", "local", "concepto_oleada11"),
    ("que es un ETC", "local", "concepto_oleada11"),
    ("que es el KID", "local", "concepto_oleada11"),
    ("que es la MiFID", "local", "concepto_oleada11"),
    ("que es el test de idoneidad", "local", "concepto_oleada11"),
    ("que es el KYC", "local", "concepto_oleada11"),
    ("que es el blanqueo de capitales", "local", "concepto_oleada11"),
    ("que es el depositario de un fondo", "local", "concepto_oleada11"),
    ("que es una cuenta omnibus", "local", "concepto_oleada11"),
    ("que es el prestamo de valores", "local", "concepto_oleada11"),
    ("que es el bono perpetuo", "local", "concepto_oleada12"),
    ("que es un CoCo", "local", "concepto_oleada12"),
    ("que es el AT1", "local", "concepto_oleada12"),
    ("que es un fallen angel", "local", "concepto_oleada12"),
    ("que es un rising star", "local", "concepto_oleada12"),
    ("que es el bono ligado a la inflacion", "local", "concepto_oleada12"),
    ("que es un TIPS", "local", "concepto_oleada12"),
    ("que es la rentabilidad a vencimiento", "local", "concepto_oleada12"),
    ("que es el YTM", "local", "concepto_oleada12"),
    ("que es el bono corporativo", "local", "concepto_oleada12"),
    ("que es el bono social", "local", "concepto_oleada12"),
    ("que es una agencia de rating", "local", "concepto_oleada12"),
    ("que es el outlook de rating", "local", "concepto_oleada12"),
    ("que es el grado de inversion", "local", "concepto_oleada12"),
    ("que es la curva de credito", "local", "concepto_oleada12"),
    ("que es el bono catastrofico", "local", "concepto_oleada12"),
    ("que es el bono senior", "local", "concepto_oleada12"),
    ("que es el capitulo 11", "local", "concepto_oleada12"),
    ("que es la prelacion de creditos", "local", "concepto_oleada12"),
    ("que es un covenant lite", "local", "concepto_oleada12"),
    ("que es la refinanciacion", "local", "concepto_oleada12"),
    ("que es el bono callable", "local", "concepto_oleada12"),
    ("que es el bono puttable", "local", "concepto_oleada12"),
    ("que es el dirty price", "local", "concepto_oleada12"),
    ("que es el clean price", "local", "concepto_oleada12"),
    ("que es el vencimiento medio", "local", "concepto_oleada12"),
    ("que es la escalera de bonos", "local", "concepto_oleada12"),
    ("que es el bond ladder", "local", "concepto_oleada12"),
    ("que es la estrategia barbell", "local", "concepto_oleada12"),
    ("que es la inmunizacion de cartera", "local", "concepto_oleada12"),
    ("que es el horizonte de inversion", "local", "concepto_oleada12"),
    ("que es el delta de una opcion", "local", "concepto_oleada12"),
    ("que es el gamma de una opcion", "local", "concepto_oleada12"),
    ("que es el theta de una opcion", "local", "concepto_oleada12"),
    ("que es el vega de una opcion", "local", "concepto_oleada12"),
    ("que es la sonrisa de volatilidad", "local", "concepto_oleada12"),
    ("que es el skew de volatilidad", "local", "concepto_oleada12"),
    ("que es in the money", "local", "concepto_oleada12"),
    ("que es out of the money", "local", "concepto_oleada12"),
    ("que es at the money", "local", "concepto_oleada12"),
    ("que es el valor temporal de una opcion", "local", "concepto_oleada12"),
    ("que es el theta decay", "local", "concepto_oleada12"),
    ("que es el ejercicio anticipado", "local", "concepto_oleada12"),
    ("que es la opcion americana", "local", "concepto_oleada12"),
    ("que es la opcion europea", "local", "concepto_oleada12"),
    ("que es el spread vertical", "local", "concepto_oleada12"),
    ("que es un straddle", "local", "concepto_oleada12"),
    ("que es un strangle", "local", "concepto_oleada12"),
    ("que es un iron condor", "local", "concepto_oleada12"),
    ("que es una mariposa de opciones", "local", "concepto_oleada12"),
    ("que es un LEAPS", "local", "concepto_oleada12"),
    ("que es un turbo", "local", "concepto_oleada12"),
    ("que es un certificado knock out", "local", "concepto_oleada12"),
]

REPEATS = 5

# Sondas EN (auditor, residual de #7371): con el flag i18n activo y locale
# EN, la cortesía fija (incluida la rama de emoji negativo) no debe llegar
# en español. Se evalúan aparte: el resto del benchmark es siempre español.
EN_CASES: list[tuple[str, str, str]] = [
    ("😢", "smalltalk", "emoji_negativo"),
    ("😭", "smalltalk", "emoji_negativo"),
    ("👎", "smalltalk", "emoji_negativo"),
    ("😡", "smalltalk", "emoji_negativo"),
    ("gracias", "smalltalk", "agradecimiento"),
]

_ES_MARKERS = ("¿", "¡", "Lo siento", "De nada", "Hasta luego", "De acuerdo")


class _StubProvider:
    """Proveedor simulado: texto fijo o fallo; nada sale a la red."""

    name = "stub"

    def __init__(self, fail: bool):
        self.fail = fail
        self.calls = 0

    async def complete(self, request):
        self.calls += 1
        if self.fail:
            raise RuntimeError("provider down")
        return LLMResponse(
            message=Message("assistant", "Respuesta natural."),
            usage=Usage(input_tokens=10, output_tokens=5, total_tokens=15),
            model="stub-model",
            provider="stub",
            request_id="req-bench",
        )


def _db(language: str | None = None) -> Session:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = Session(engine)
    session.info["tenant_id"] = "tenant-bench"
    if language is not None:
        # Como get_db en la petición real: el idioma llega por la cabecera
        # firmada y answer() fija el scope del hilo worker desde db.info.
        session.info["language"] = language
    return session


def _run_case(question: str, fail: bool, language: str | None = None) -> dict:
    provider = _StubProvider(fail)
    started = time.perf_counter()
    response = asyncio.run(
        ChatService(provider).answer(_db(language), question, "portfolio", None)
    )
    latency_ms = (time.perf_counter() - started) * 1000.0
    return {
        "model": response.model,
        "answer": response.answer or "",
        "llm_calls": provider.calls,
        "latency_ms": latency_ms,
    }


def _english_leak(answer: str) -> bool:
    return any(marker in answer for marker in _EN_MARKERS)


def evaluate(fail: bool) -> dict:
    cases = []
    for question, expected, label in CASES:
        runs = [_run_case(question, fail) for _ in range(REPEATS)]
        answer = runs[0]["answer"]
        models = {run["model"] for run in runs}
        llm_calls = {run["llm_calls"] for run in runs}
        latency = statistics.median(run["latency_ms"] for run in runs)
        cases.append(
            {
                "case": label,
                "question": question,
                "expected": expected,
                "model": runs[0]["model"],
                "models_consistent": len(models) == 1,
                "llm_calls": runs[0]["llm_calls"],
                "llm_calls_consistent": len(llm_calls) == 1,
                "answer": answer,
                "latency_ms_median": round(latency, 3),
                "english_leak": _english_leak(answer),
                "casual_refusal": expected in ("casual", "empty") and _DATA_REFUSAL in answer,
                "social_wh_refusal_kept": expected == "casq" and _DATA_REFUSAL in answer,
                "no_llm_violation": expected in ("smalltalk", "local", "empty")
                and any(run["llm_calls"] > 0 for run in runs),
            }
        )
    total = len(cases)
    summary = {
        "provider_down": fail,
        "cases": total,
        "english_leaks": sum(1 for c in cases if c["english_leak"]),
        "casual_refusals": sum(1 for c in cases if c["casual_refusal"]),
        "no_llm_violations": sum(1 for c in cases if c["no_llm_violation"]),
        "routed_as_expected": sum(
            1
            for c in cases
            if {
                "smalltalk": "small-talk",
                "local": "local-educational",
                "empty": "small-talk",
            }.get(c["expected"], c["model"]) == c["model"]
            or c["expected"] in ("llm", "casual", "casq")
        ),
        "latency_ms_median": round(statistics.median(c["latency_ms_median"] for c in cases), 3),
        "latency_ms_max": round(max(c["latency_ms_median"] for c in cases), 3),
    }
    return {"summary": summary, "cases": cases}


def evaluate_en() -> dict:
    """Sondas EN: flag i18n activo + locale EN; fuga de español es el fallo."""
    import os

    from app.core.config import get_settings

    os.environ["I18N_GENERATION_ENABLED"] = "true"
    get_settings.cache_clear()
    try:
        cases = []
        for question, expected, label in EN_CASES:
            runs = [_run_case(question, False, "en") for _ in range(REPEATS)]
            answer = runs[0]["answer"]
            latency = statistics.median(run["latency_ms"] for run in runs)
            cases.append(
                {
                    "case": label,
                    "question": question,
                    "expected": expected,
                    "model": runs[0]["model"],
                    "llm_calls": runs[0]["llm_calls"],
                    "answer": answer,
                    "latency_ms_median": round(latency, 3),
                    "spanish_leak": any(marker in answer for marker in _ES_MARKERS),
                    "no_llm_violation": expected == "smalltalk"
                    and any(run["llm_calls"] > 0 for run in runs),
                }
            )
        summary = {
            "provider_down": False,
            "cases": len(cases),
            "spanish_leaks": sum(1 for c in cases if c["spanish_leak"]),
            "no_llm_violations": sum(1 for c in cases if c["no_llm_violation"]),
            "latency_ms_median": round(
                statistics.median(c["latency_ms_median"] for c in cases), 3
            ),
        }
        return {"summary": summary, "cases": cases}
    finally:
        os.environ.pop("I18N_GENERATION_ENABLED", None)
        get_settings.cache_clear()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", help="Guarda el resultado completo en JSON.")
    parser.add_argument("--compare", help="JSON previo para tabla antes/después.")
    args = parser.parse_args()

    result = {
        "ok": evaluate(fail=False),
        "down": evaluate(fail=True),
        "en": evaluate_en(),
    }
    for mode in ("ok", "down"):
        s = result[mode]["summary"]
        print(
            f"[{mode:>4}] casos={s['cases']} fugas_en={s['english_leaks']} "
            f"negativas_casual={s['casual_refusals']} llamadas_llm_indebidas={s['no_llm_violations']} "
            f"latencia_med={s['latency_ms_median']}ms max={s['latency_ms_max']}ms"
        )
    s = result["en"]["summary"]
    print(
        f"[  en] casos={s['cases']} fugas_es={s['spanish_leaks']} "
        f"llamadas_llm_indebidas={s['no_llm_violations']} "
        f"latencia_med={s['latency_ms_median']}ms"
    )
    if args.out:
        Path(args.out).write_text(json.dumps(result, ensure_ascii=False, indent=2))
        print(f"guardado en {args.out}")
    if args.compare:
        before = json.loads(Path(args.compare).read_text())
        for mode in ("ok", "down", "en"):
            if mode not in before:
                continue
            b, a = before[mode]["summary"], result[mode]["summary"]
            print(f"[{mode}] antes -> después:")
            for key in b.keys() & a.keys():
                if isinstance(b[key], (int, float)):
                    print(f"  {key}: {b[key]} -> {a[key]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
