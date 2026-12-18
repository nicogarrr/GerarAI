"""Reglas de agrupación de historias (news_story_cluster) fijadas con casos
límite y negativos. El índice ya tiene su test de equivalencia; aquí se fija
el criterio documentado en el módulo: ventana de 48 h, mínimo de tokens de
firma, umbrales Jaccard/contención y la vía de tokens distintivos."""

from datetime import UTC, datetime, timedelta
from itertools import count

from app.models import Company
from app.models.entities import NewsEvent
from app.services.news_headline_translation import fingerprint, original_headline
from app.services.news_story_cluster import (
    CONTAINMENT_MIN,
    JACCARD_MIN,
    StoryClusterIndex,
    StoryGroup,
    _company_tokens,
    distinctive,
    event_signature,
    exact_key,
    same_story,
    signature,
)

NOW = datetime(2026, 11, 8, 12, tzinfo=UTC)

# Cada nota de un fixture lleva SU URL salvo que el test pruebe la identidad
# por URL: la misma URL canónica ES el mismo artículo (dedupe por URL) y
# agruparía aunque la regla bajo prueba (ráfaga, guard de idioma) rechace el
# par. Compartir «example.com/wire» en todos los eventos escondía la regla
# que cada test quería aislar (16 fallos preexistentes en 9f293ebf).
_URL_SEQ = count(1)


def _unique_wire_url() -> str:
    return f"https://example.com/wire/{next(_URL_SEQ)}"


def _sig(*tokens: str) -> set[str]:
    return set(tokens)


class TestSameStoryVentana:
    # La ventana documentada es de 48 h: el literal fija la regla y rompe el
    # test si alguien cambia WINDOW en el módulo.
    VENTANA_48H = timedelta(hours=48)

    def test_dentro_de_la_ventana_agrupa(self):
        sig = _sig("fotovoltaica", "desplome", "aranceles")
        assert same_story(sig, sig, NOW, NOW - (self.VENTANA_48H - timedelta(minutes=1)))

    def test_fuera_de_la_ventana_no_agrupa_aunque_la_firma_sea_identica(self):
        sig = _sig("fotovoltaica", "desplome", "aranceles")
        assert not same_story(sig, sig, NOW, NOW - (self.VENTANA_48H + timedelta(minutes=1)))


class TestSameStoryFirmaMinima:
    def test_firma_de_dos_tokens_identica_no_agrupa(self):
        # Titulares de una o dos palabras: la regla de solape no aplica aunque
        # Jaccard sea 1.0 (los agrupa exact_key, no same_story).
        sig = _sig("merger", "chip")
        assert not same_story(sig, sig, NOW, NOW)

    def test_firma_de_tres_tokens_identica_agrupa(self):
        sig = _sig("merger", "chip", "rally")
        assert same_story(sig, sig, NOW, NOW)


class TestSameStoryUmbrales:
    def test_jaccard_en_el_umbral_agrupa(self):
        # 2 compartidos / 4 unión = 0.50 exacto.
        assert same_story(_sig("aa", "bb", "cc"), _sig("aa", "bb", "dd"), NOW, NOW)

    def test_por_debajo_de_todos_los_umbrales_no_agrupa(self):
        # Jaccard 2/7 ~= 0.29, contención 2/4 = 0.50, sin distintivos compartidos.
        assert not same_story(
            _sig("w01", "w02", "w03", "w04"),
            _sig("w01", "w02", "w05", "w06", "w07"),
            NOW,
            NOW,
        )

    def test_contencion_en_el_umbral_agrupa(self):
        # 13 compartidos / firma menor de 20 = 0.65 exacto; Jaccard 13/32 < 0.50.
        shared = {f"s{i:02d}" for i in range(13)}
        sig_a = shared | {f"a{i:02d}" for i in range(12)}
        sig_b = shared | {f"b{i:02d}" for i in range(7)}
        assert len(sig_a & sig_b) / len(sig_a | sig_b) < JACCARD_MIN
        assert same_story(sig_a, sig_b, NOW, NOW)

    def test_contencion_justo_por_debajo_no_agrupa(self):
        # 12/19 ~= 0.63 < 0.65 y Jaccard 12/31 < 0.50, sin distintivos.
        shared = {f"s{i:02d}" for i in range(12)}
        sig_a = shared | {f"a{i:02d}" for i in range(12)}
        sig_b = shared | {f"b{i:02d}" for i in range(7)}
        assert len(sig_a & sig_b) / min(len(sig_a), len(sig_b)) < CONTAINMENT_MIN
        assert not same_story(sig_a, sig_b, NOW, NOW)

    def test_dos_distintivos_compartidos_agrupan_con_solape_bajo(self):
        # Jaccard 2/10 y contención 2/5, pero dos tokens raros compartidos.
        sig_a = _sig("fotovoltaica", "desplome", "w01", "w02", "w03")
        sig_b = _sig("fotovoltaica", "desplome", "w04", "w05", "w06", "w07", "w08")
        assert same_story(sig_a, sig_b, NOW, NOW)

    def test_un_solo_distintivo_compartido_no_basta(self):
        sig_a = _sig("fotovoltaica", "w01", "w02", "w03", "w04")
        sig_b = _sig("fotovoltaica", "w05", "w06", "w07", "w08", "w09", "w10")
        assert not same_story(sig_a, sig_b, NOW, NOW)

    def test_sin_tokens_compartidos_no_agrupa(self):
        assert not same_story(
            _sig("fotovoltaica", "desplome", "aranceles"),
            _sig("chip", "rally", "guidance"),
            NOW,
            NOW,
        )


class TestSignature:
    def test_quita_stopwords_en_ambos_idiomas_y_el_ticker(self):
        company_tokens = _company_tokens("TSLA", None)
        sig = signature("TSLA and the market cae tras los resultados", company_tokens)
        assert "tsla" not in sig
        assert "and" not in sig and "the" not in sig
        assert "tras" not in sig and "los" not in sig
        assert "cae" in sig

    def test_el_vocabulario_financiero_generico_se_queda_en_la_firma(self):
        # Lo filtra distinctive(), no signature(): forma parte del solape.
        # La firma singulariza el plural ligero (-s final): earnings ->
        # earning, results -> result; es el diseño que casa la republicación
        # en singular con la de plural.
        sig = signature("Earnings results guidance", set())
        assert sig == {"earning", "result", "guidance"}

    def test_pliega_tildes_y_descarta_tokens_de_un_caracter(self):
        sig = signature("Acción y inversión a largo plazo", set())
        assert "accion" in sig
        assert "inversion" in sig
        assert "y" not in sig and "a" not in sig

    def test_tokens_de_empresa_incluyen_el_nombre_completo(self):
        company = Company(ticker="MTSF", name="Mundo Torres Solar")
        company_tokens = _company_tokens(company.ticker, company)
        sig = signature("Mundo Torres anuncia una ampliación fotovoltaica", company_tokens)
        # Todos los tokens del nombre de la empresa salen de la firma.
        assert "mundo" not in sig and "torres" not in sig and "solar" not in sig
        assert "ampliacion" in sig and "fotovoltaica" in sig


class TestDistinctive:
    def test_solo_alfabeticos_largos_fuera_del_vocabulario_generico(self):
        tokens = _sig("fotovoltaica", "earnings", "resultados", "q32026", "corto")
        assert distinctive(tokens) == {"fotovoltaica"}

    def test_el_generico_financiero_no_distingue_aunque_sea_largo(self):
        assert distinctive(_sig("resultados", "trimestral", "recomendacion")) == set()

    def test_el_generico_en_forma_stemmed_tampoco_distingue(self):
        # Regresión: la firma llega singularizada y el vocabulario genérico
        # estaba solo en plural, así que «earning»/«resultado»/«holding»
        # contaban como distintivos y dos historias que solo comparten
        # vocabulario financiero común se juntaban por la vía distintiva.
        sig = signature("Earnings holdings acciones resultados analistas inversores", set())
        assert distinctive(sig) == set()
        sig_a = signature("Earnings holdings fotovoltaica desplome aranceles", set())
        sig_b = signature("Earnings holdings chip rally guidance", set())
        assert not same_story(sig_a, sig_b, NOW, NOW)


class TestExactKey:
    def test_insensible_a_mayusculas_tildes_y_signos(self):
        assert exact_key("¡Tesla Cae un 3%!") == exact_key("tesla   cae un 3%")

    def test_colapsa_espacios_y_descarta_lo_no_alfanumerico(self):
        # exact_key también singulariza: la republicación en plural casa con la de singular.
        assert exact_key("  Nvidia  —  resultados  ") == "nvidia resultado"


def _event(title: str, translation: str | None = None) -> NewsEvent:
    metadata: dict = {"connector": "rss", "date_source": "source"}
    if translation is not None:
        metadata["headline_translation"] = {
            "fingerprint": fingerprint(title),
            "status": "translated",
            "text": translation,
        }
    return NewsEvent(
        tenant_id=1,
        company_id=None,
        title=title,
        source="rss",
        url="https://example.com/1",
        date=NOW,
        metadata_=metadata,
    )


class TestEventSignature:
    def test_une_titular_original_y_traduccion_cacheada(self):
        event = _event(
            "Microsoft announces fotovoltaica partnership in Seville",
            "Microsoft anuncia una alianza fotovoltaica en Sevilla",
        )
        sig = event_signature(event, None)
        # Tokens de los dos idiomas: la firma no queda en un solo idioma.
        # announces -> announce (stem -s); alianza viene de la traducción.
        assert "announce" in sig and "alianza" in sig
        assert "fotovoltaica" in sig

    def test_traduccion_con_huella_obsoleta_se_ignora(self):
        event = _event("Microsoft announces fotovoltaica partnership", "texto traducido")
        event.metadata_["headline_translation"]["fingerprint"] = "0" * 64
        sig = event_signature(event, None)
        assert "traducido" not in sig
        assert "announce" in sig  # announces -> announce (stem -s)

    def test_sin_traduccion_usa_el_titular_original(self):
        event = _event("Solo titular original disponible")
        assert original_headline(event) == "Solo titular original disponible"
        sig = event_signature(event, None)
        assert "titular" in sig and "original" in sig


class TestRafagaMultilingueMismoMinuto:
    """PR-E: la misma nota de agencia en N idiomas (mismo emisor, mismo
    minuto, misma empresa) se agrupa aunque las firmas por tokens no se
    toquen entre idiomas. Caso real prod 3-dic-2026: Business Wire publicó
    «Think on Your Feet/Jazz» en 6 idiomas con dos timestamps exactos."""

    TITULARES_2014 = [
        "Think on Your Feet® presenta Jazz, un nuevo instructor de comunicación de IA",
        "Think on Your Feet® apresenta o Jazz, novo instrutor de comunicação por IA",
        "Think on Your Feet® lance Jazz, un nouveau coach de communication par IA",
        "Think on Your Feet® stellt „Jazz“ vor, einen neuen KI-Kommunikationscoach",
    ]
    TITULARES_2027 = [
        "Samenvatting: Think on Your Feet® introduceert Jazz, een nieuwe AI-communicatiecoach",
        "Riassunto: Think on Your Feet® presenta Jazz, un nuovo coach di comunicazione basato sull'IA",
    ]

    def _company(self) -> Company:
        return Company(
            id=7, ticker="TYOF", name="Think on Your Feet Inc.", exchange="NASDAQ",
            currency="USD", company_type="holding", valuation_model="unassigned",
        )

    def _wire_event(
        self, title: str, date: datetime, source: str = "Business Wire",
        url: str | None = None,
    ) -> NewsEvent:
        return NewsEvent(
            tenant_id=1, company_id=self._company().id, title=title, source=source,
            url=url or _unique_wire_url(), date=date,
            metadata_={"connector": "rss", "date_source": "source"},
        )

    def _cluster(self, events: list[NewsEvent], company: Company) -> int:
        index = StoryClusterIndex()
        visibles = 0
        for event in events:
            sig = event_signature(event, company)
            group = index.find(event, company, sig)
            if group is not None:
                index.absorb(group, event, sig)
            else:
                index.add(StoryGroup(event=event, company=company, signature=sig, text_key=exact_key(original_headline(event))))
                visibles += 1
        return visibles

    def test_seis_idiomas_dos_rafagas_quedan_en_dos_filas(self):
        company = self._company()
        base = NOW.replace(hour=20, minute=14, second=0, microsecond=0)
        events = [self._wire_event(t, base) for t in self.TITULARES_2014]
        events += [self._wire_event(t, base.replace(minute=27)) for t in self.TITULARES_2027]
        # Sin la regla: 6 filas (firmas disjuntas entre idiomas). Con ella: 2.
        assert self._cluster(events, company) == 2

    def test_distinto_minuto_no_agrupa(self):
        company = self._company()
        base = NOW.replace(hour=20, minute=14, second=0, microsecond=0)
        events = [
            self._wire_event("Think on Your Feet® presenta Jazz", base),
            self._wire_event("Think on Your Feet® stellt Jazz vor", base.replace(minute=15)),
        ]
        assert self._cluster(events, company) == 2

    def test_distinta_fuente_no_agrupa(self):
        company = self._company()
        base = NOW.replace(hour=20, minute=14, second=0, microsecond=0)
        events = [
            self._wire_event("Think on Your Feet® presenta Jazz", base, source="Business Wire"),
            self._wire_event("Think on Your Feet® stellt Jazz vor", base, source="PR Newswire"),
        ]
        assert self._cluster(events, company) == 2

    def test_medio_generico_mismo_minuto_no_agrupa(self):
        # Gate roja 3-dic-2026 (tests/test_news_ticker_filter.py:339): dos
        # historias DISTINTAS de la misma empresa en el mismo minuto desde un
        # medio genérico (no agencia de notas) no son una ráfaga multilingüe;
        # fundirlas escondía una historia real de la portada. Titulares sin
        # solape de tokens para aislar la regla de ráfaga de la de firma.
        company = self._company()
        base = NOW.replace(hour=20, minute=14, second=0, microsecond=0)
        for source in ("rss", "KTVB", "The Business Journals"):
            events = [
                self._wire_event("NVDA NVIDIA unveils new Blackwell chip", base, source=source),
                self._wire_event("Chipmakers rally on export news", base, source=source),
            ]
            assert self._cluster(events, company) == 2, source

    def test_agencia_normaliza_mayusculas_y_espacios(self):
        # La lista de agencias casa variantes de escritura del mismo emisor.
        company = self._company()
        base = NOW.replace(hour=20, minute=14, second=0, microsecond=0)
        events = [
            self._wire_event(self.TITULARES_2014[0], base, source="business wire"),
            self._wire_event(self.TITULARES_2014[3], base, source="Business  Wire"),
        ]
        assert self._cluster(events, company) == 1

    def test_sec_mismo_minuto_no_agrupa(self):
        # EDGAR acepta forms distintos de la misma empresa en el mismo
        # minuto (y guarda medianoche): dos forms distintos no son una
        # ráfaga multilingüe. Titulares sin solape de tokens para aislar
        # la regla de ráfaga de la de similitud de firma.
        company = self._company()
        base = NOW.replace(hour=0, minute=0, second=0, microsecond=0)
        events = [
            self._wire_event("Declaración de participación (SCHEDULE 13G)", base, source="SEC"),
            self._wire_event("Informe anual (10-K)", base, source="SEC"),
        ]
        assert self._cluster(events, company) == 2

    def test_sin_empresa_no_agrupa_aunque_sean_mismo_minuto_y_fuente(self):
        company = self._company()
        base = NOW.replace(hour=20, minute=14, second=0, microsecond=0)
        events = [self._wire_event(t, base) for t in self.TITULARES_2014[:2]]
        for event in events:
            event.company_id = None
        index = StoryClusterIndex()
        visibles = 0
        for event in events:
            sig = event_signature(event, None)
            group = index.find(event, None, sig)
            if group is not None:
                index.absorb(group, event, sig)
            else:
                index.add(StoryGroup(event=event, company=None, signature=sig, text_key=exact_key(original_headline(event))))
                visibles += 1
        assert visibles == 2

    def test_fecha_no_de_publicacion_no_agrupa(self):
        # NO-FAV A5-1: con date_source «ingested_at_fallback» o
        # «gdelt_first_seen», todo lo que un feed trae en la misma pasada
        # comparte minuto y titulares sin relacion se ocultarian. La regla
        # solo aplica con fecha de publicacion (date_source == "source").
        company = self._company()
        base = NOW.replace(hour=20, minute=14, second=0, microsecond=0)
        for fallback in ("ingested_at_fallback", "gdelt_first_seen"):
            events = [
                self._wire_event("Acme reports record fourth quarter revenue and raises outlook", base),
                self._wire_event("Acme announces quarterly dividend of 25 cents per share", base),
            ]
            for event in events:
                event.metadata_["date_source"] = fallback
            assert self._cluster(events, company) == 2, fallback

    def test_un_extremo_sin_fecha_de_publicacion_no_agrupa(self):
        # La fecha de publicacion se exige en AMBOS eventos.
        company = self._company()
        base = NOW.replace(hour=20, minute=14, second=0, microsecond=0)
        first = self._wire_event("Acme reports record fourth quarter revenue and raises outlook", base)
        second = self._wire_event("Acme announces quarterly dividend of 25 cents per share", base)
        second.metadata_["date_source"] = "ingested_at_fallback"
        assert self._cluster([first, second], company) == 2

    def test_macro_con_empresa_no_agrupa(self):
        # NO-FAV A5-2: el carril macro se excluye siempre, tambien con
        # empresa atribuida (la guarda de empresa sola no bastaba).
        company = self._company()
        base = NOW.replace(hour=20, minute=14, second=0, microsecond=0)
        events = [
            self._wire_event("Acme reports record fourth quarter revenue and raises outlook", base),
            self._wire_event("Acme announces quarterly dividend of 25 cents per share", base),
        ]
        for event in events:
            event.metadata_["news_lane"] = "macro"
        assert self._cluster(events, company) == 2

    def test_sec_normalizado_no_agrupa(self):
        # NO-FAV A5-3: la exclusion de SEC es por prefijo normalizado
        # (case-insensitive): «sec» y «SEC EDGAR» son el mismo emisor.
        company = self._company()
        base = NOW.replace(hour=0, minute=0, second=0, microsecond=0)
        for source in ("sec", "SEC EDGAR"):
            events = [
                self._wire_event("Declaración de participación (SCHEDULE 13G)", base, source=source),
                self._wire_event("Informe anual (10-K)", base, source=source),
            ]
            assert self._cluster(events, company) == 2, source

    def test_misma_url_canonica_agrupa_aunque_la_rafaga_rechace(self):
        # La identidad por URL no se debilita al dar URLs únicas a los demás
        # fixtures: mismo artículo re-ingerido (tracking aparte) con titular
        # reescrito, otra fuente y otro minuto sigue siendo UNA fila.
        company = self._company()
        base = NOW.replace(hour=20, minute=14, second=0, microsecond=0)
        events = [
            self._wire_event(
                "Acme reports record fourth quarter revenue and raises outlook",
                base, url="https://example.com/wire/nota-1",
            ),
            self._wire_event(
                "Quarterly outlook raised after strong demand across regions",
                base.replace(minute=40), source="PR Newswire",
                url="https://www.example.com/wire/nota-1?utm_source=feed",
            ),
        ]
        assert self._cluster(events, company) == 1

    def test_manual_mismo_minuto_no_agrupa(self):
        # Entradas humanas rapidas sobre la misma empresa no son ráfaga.
        company = self._company()
        base = NOW.replace(hour=20, minute=14, second=0, microsecond=0)
        events = [
            self._wire_event("Inventario fisico completado", base, source="manual"),
            self._wire_event("Visita al cliente principal", base, source="manual"),
        ]
        assert self._cluster(events, company) == 2


class TestGuardInglesDensoRafaga:
    """Guard de la ráfaga mismo-minuto (dry-run #6796 en prod, 3-dic-2026):
    dos titulares AMBOS claramente ingleses con firmas disjuntas son dos
    notas de prensa distintas — la agencia publica como mucho una versión
    inglesa por nota. Los 20 casos son los grupos reales «multilingüe-o-FP»
    del dry-run (410.384 eventos, 30 días): 15 FP reales (100% ingleses,
    no fusionan) y 5 traducciones legítimas (mezclan idiomas, fusionan).
    """

    def _company(self) -> Company:
        return Company(
            id=7, ticker="BRK.B", name="Berkshire Hathaway", exchange="NYSE",
            currency="USD", company_type="holding", valuation_model="unassigned",
        )

    def _event(self, title: str, date: datetime) -> NewsEvent:
        return NewsEvent(
            tenant_id=1, company_id=self._company().id, title=title, source="Business Wire",
            url=_unique_wire_url(), date=date,
            metadata_={"connector": "rss", "date_source": "source"},
        )

    def _cluster(self, titles: list[str]) -> int:
        company = self._company()
        base = NOW.replace(hour=14, minute=0, second=0, microsecond=0)
        index = StoryClusterIndex()
        visibles = 0
        for title in titles:
            event = self._event(title, base)
            sig = event_signature(event, company)
            group = index.find(event, company, sig)
            if group is not None:
                index.absorb(group, event, sig)
            else:
                index.add(StoryGroup(event=event, company=company, signature=sig, text_key=exact_key(original_headline(event))))
                visibles += 1
        return visibles

    TRADUCCIONES = [
        [
            "Az SGCA a kommunikációs kiválóságot díjazza Ázsiában, Európában és az arab világban",
            "Plebiscyt SGCA wyróżnia doskonałość komunikacyjną w Azji, Europie i świecie arabskim",
            "SGCA oceňuje mimořádné výsledky v oblasti komunikace v Asii, Evropě a arabském světě",
        ],
        [
            "L'SGCA premia l'eccellenza nella comunicazione in Asia, Europa e nel mondo arabo",
            "SGCA huldigt uitmuntendheid op het gebied van communicatie in Azië, Europa en de Arabische wereld",
        ],
        [
            "Rimini Street獲CANUT第三方維護綱要協議授權",
            "CANUT wybiera Rimini Street jako dostawcę zewnętrznej obsługi na podstawie umowy ramowej",
        ],
        [
            "Rimini Street erhält Rahmenvertrag für Drittanbieter-Wartung von CANUT",
            "Rimini Street obtiene un acuerdo marco de CANUT para prestar servicios de soporte a terceros",
        ],
        [
            "IVE’s GAEUL to Host New Documentary as AI Avatar from Contents Lab HU, Targeting the Chinese-Language Market",
            "IVE秋天化身AI主持人 瞄準華語市場的韓國新創跨界虎傳媒推出新型態節目",
        ],
    ]

    NOTAS_DISTINTAS = [
        [
            "GumGum Launches Agency Partnerships Team to Accelerate Mindset Adoption and Integrations",
            "Rimini Street Awarded CANUT Third-Party Maintenance Framework Agreement",
            "Airalo Releases 2026 Travel Report: Coolcations, Asia’s Surge, and Regional Dupes Reshape North American Travel",
            "TD SYNNEX Report: AI Spending Is Surging, but Revenue Isn’t Keeping Pace",
        ],
        [
            "Triple-I Multistate Legal System Abuse Campaign Wins Gold MarCom Award for Integrated Marketing",
            "Forrester Unveils New Integration With Slack at Its Technology & Innovation Forum East",
        ],
        [
            "Versigent CFO to Participate in RBC Capital Markets Global Industrials Conference on November 17",
            "Vistance Networks Announces CEO Succession Plan",
        ],
        [
            "USA TODAY Co. Announces Third Quarter Results, $100 Million Cost Reduction Program & Plans to Opportunistically Repurchase Shares",
            "Sprinklr Bolsters Leadership Suite with the Addition of Three Senior Leaders to Help Accelerate Innovation, Drive Transformation",
            "New Research: Enterprises Embrace NaaS and MNS, but Observability and Compliance Gaps Persist",
        ],
        [
            "Experian's New Documentary RECLAIM Shows How Financial Access and Innovation Are Creating Opportunity Around the World",
            "GainbridgeSM Appoints Peter Bishop as Vice President of Marketing",
            "Telecom Carriers Move Toward Unified, AI-based Architectures",
            "World Wide Technology Announces Partnership with Rising U.S. Star Amateur Golfer Jay Leng Jr.",
            "Beacon Holdings Secures Strategic Investment from CPP Investments to Scale AI Across the Real Economy",
        ],
        [
            "proteanTecs Appoints Head of Cadence Japan Toshifumi Kaneko to Advisory Board",
            "GeoLinks Bets Big on Las Vegas, Announces Plans for 16-Tower Licensed Spectrum Network",
        ],
        [
            "Grindr Inc. Reports Third Quarter 2026 Revenue Growth of 22%, Raises 2026 Guidance and Provides Initial 2027 Outlook",
            "Pattern Named to the 2026 America's Top 100 Most Loved Workplaces®, as Featured in the Wall Street Journal",
            "MNTN to Participate in Upcoming Investor Conferences",
            "Arlo Reports Third Quarter 2026 Results",
        ],
        [
            "PROG Holdings, Inc. Declares Dividend",
            "Cable One Reports Third Quarter 2026 Results",
        ],
        [
            "John Cena and Chime® Make the Holidays the Most Rewarding Time of the Year with New Campaign",
            "Fiber Broadband Association Opens Registration for Fiber Connect 2027",
        ],
        [
            "Snap a Pizza Pic, Get a FREE Pizza: Customers Help Papa Johns on Its Journey to Better",
            "Alliant Insurance Services Wins Platinum MarCom Award for “The Art of Risk” Campaign at RIMS RISKWORLD® 2026",
        ],
        [
            "Nextdoor to Participate in Upcoming Investor Conferences",
            "Bilt Introduces the Operating System for Neighborhoods, Bilt Neighborhood OS™, Connecting Businesses and Communities to Neighborhoods",
        ],
        [
            "Kinsta Launches Vulnerability Protection, Powered by Patchstack, to Protect WordPress Sites at No Extra Cost",
            "PHY Wireless and Nova Mobile Systems Bring Ultra-Low-Power Location Intelligence to Next-Generation IoT Tracking",
        ],
        [
            "Blue Buffalo’s Love Made Fresh Gives Dogs a Seat at the Thanksgiving Table with Limited-Edition Dinnerware Collection",
            "Keysight Expands High-Power Test Portfolio for Broader Power Validation",
            "Orvera AI Named Highly Commended for CX Transformation of the Year at the CX Awards 2026",
        ],
        [
            "Astronics Corporation Reports Record Operating Income on 28% Sales Growth for Third Quarter 2026",
            "Ooma Schedules Release of Third Quarter Fiscal 2027 Results",
        ],
    ]

    def test_traducciones_legitimas_fusionan(self):
        for titles in self.TRADUCCIONES:
            assert self._cluster(titles) == 1, titles[0]

    def test_notas_distintas_en_ingles_no_fusionan(self):
        for titles in self.NOTAS_DISTINTAS:
            assert self._cluster(titles) == len(titles), titles[0]

    def test_limite_inferior_fraccion_fijado(self):
        # Reserva A3-1: dos titulares reales del dry-run con fracción en
        # [0,3; 0,5) y < 2 marcadores fijan el límite inferior — los mutantes
        # 0,5->0,4 y 0,5->0,3 los vuelven «densos» y mueren aquí.
        from app.services.news_story_cluster import _company_tokens, _english_dense

        company = self._company()
        ctokens = _company_tokens(company.ticker, company)
        # fracción 0,33, 0 marcadores (medido)
        assert not _english_dense(
            "Rimini Street erhält Rahmenvertrag für Drittanbieter-Wartung von CANUT", ctokens
        )
        # fracción 0,36, 1 marcador (medido)
        assert not _english_dense(
            "Az SGCA a kommunikációs kiválóságot díjazza Ázsiában, Európában és az arab világban",
            ctokens,
        )

    def test_marcadores_que_tambien_son_ingleses_no_descartan(self):
        # Reserva A3-2: «van», «in», «over», «hat»... no pintan un titular
        # inglés de no-inglés — los marcadores germánicos/eslavos solo
        # cuentan si el token no es inglés frecuente (mata el mutante
        # «quitar el filtro de vocabulario inglés»).
        from app.services.news_story_cluster import _english_dense

        assert _english_dense("Over the top: Van Persie hat trick seals it", set())
        assert _english_dense("Van Jones weighs in on the new market rally", set())
        assert _english_dense(
            "GeoLinks Bets Big on Las Vegas, Announces Plans for 16-Tower Licensed Spectrum Network",
            set(),
        )

    def test_plantilla_resultados_la_rechaza_la_rafaga(self):
        # VTEX vs Consensus (dry-run 21:01): la ráfaga los rechaza por ambos
        # ingleses; que en portada acaben juntos es obra de same_story
        # (contención 0,714 entre plantillas de resultados trimestrales),
        # regla distinta y anterior a este guard — deuda candidata aparte.
        from app.services.news_story_cluster import _company_tokens, _wire_pair_allowed

        company = self._company()
        ctokens = _company_tokens(company.ticker, company)
        assert not _wire_pair_allowed(
            "VTEX Reports Third Quarter 2026 Financial Results",
            "Consensus Cloud Solutions, Inc. Reports Third Quarter 2026 Results; Releases Q4 2026 Guidance",
            ctokens,
        )
