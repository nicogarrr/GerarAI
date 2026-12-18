"""StoryClusterIndex: mismas agrupaciones que el recorrido lineal (find_group),
con coste ~lineal en escaneos profundos de portada."""

import random
from datetime import UTC, datetime, timedelta

from app.models.entities import Company, NewsEvent
from app.services.news_headline_translation import original_headline
from app.services.news_story_cluster import (
    StoryClusterIndex,
    StoryGroup,
    absorb,
    canonical_url_key,
    event_signature,
    exact_key,
    find_group,
    same_story,
)

NOW = datetime(2026, 10, 18, 12, tzinfo=UTC)
WORDS = ["tesla", "nvda", "apple", "bonds", "yields", "inflation", "fed", "oil", "china", "merger", "lawsuit", "earnings", "chip", "rally", "slump", "guidance", "dividend", "buyback", "stake", "outlook", "profit", "quarter"]


def _event(i: int, title: str, *, lane: str | None = None, minutes: int = 30, company_id=None, metadata=None):
    md = {"connector": "rss", "date_source": "source"}
    if lane:
        md["news_lane"] = lane
    if metadata:
        md.update(metadata)
    return NewsEvent(
        tenant_id=1,
        company_id=company_id,
        title=title,
        source="rss",
        url=f"https://example.com/{i}",
        date=NOW - timedelta(minutes=minutes * i),
        metadata_=md,
    )


def _naive(events):
    """Agrupación con la lista plana (algoritmo anterior)."""
    groups: list[StoryGroup] = []
    for ev in events:
        sig = event_signature(ev, None)
        group = find_group(groups, ev, None, sig)
        if group is not None:
            absorb(group, ev)
            continue
        groups.append(StoryGroup(event=ev, company=None, signature=sig, text_key=exact_key(original_headline(ev))))
    return [(g.event.url, len(g.coverage)) for g in groups]


def _indexed(events):
    idx = StoryClusterIndex()
    for ev in events:
        sig = event_signature(ev, None)
        group = idx.find(ev, None, sig)
        if group is not None:
            idx.absorb(group, ev, sig)
            continue
        idx.add(StoryGroup(event=ev, company=None, signature=sig, text_key=exact_key(original_headline(ev))))
    return [(g.event.url, len(g.coverage)) for g in idx.groups]


def test_index_matches_naive_on_random_feeds():
    rng = random.Random(20261102)
    for seed in range(6):
        rnd = random.Random(seed)
        events = []
        for i in range(160):
            kind = rnd.random()
            if kind < 0.25 and events:
                # misma historia reescrita: comparte la mayoría de tokens
                prev = rnd.choice(events)
                title = prev.title + " actualización"
            elif kind < 0.4 and events:
                # titular literal repetido (dedup exacto)
                title = rnd.choice(events).title
            elif kind < 0.5:
                # solo stopwords/empresa: firma vacía
                title = "the and of"
            else:
                title = " ".join(rnd.sample(WORDS, 5) + [f"token{rnd.randint(0, 9999)}"])
            lane = rnd.choice([None, None, "macro"])
            events.append(_event(i, title, lane=lane, minutes=rnd.choice([5, 30, 3000])))
        assert _indexed(events) == _naive(events), f"seed {seed}"
    rng.random()  # silencia linters sobre rng sin uso


def test_literal_match_keeps_first_group_even_with_story_candidates():
    # A y B comparten firma pero quedaron en grupos separados por la ventana de
    # 48 h. El evento nuevo: misma historia que A (dentro de ventana) y titular
    # literal de B. El recorrido lineal absorbe en A (el primero insertado que
    # casa); el índice debe devolver el mismo grupo, no el literal más cómodo.
    events = [
        _event(0, "fed recorta tipos tokena empresaa caso", minutes=1),          # t0
        _event(1, "fed recorta tipos tokena empresaa informe", minutes=61 * 60), # t0 + 61 h: fuera de ventana
    ]
    new = NewsEvent(
        tenant_id=1, company_id=None, title="fed recorta tipos tokena empresaa informe",
        source="rss", url="https://example.com/nuevo", date=NOW - timedelta(minutes=90),
        metadata_={"connector": "rss", "date_source": "source"},
    )
    naive_groups = []
    idx = StoryClusterIndex()
    for ev in events + [new]:
        sig = event_signature(ev, None)
        group = find_group(naive_groups, ev, None, sig)
        if group is not None:
            absorb(group, ev)
        else:
            naive_groups.append(StoryGroup(event=ev, company=None, signature=sig, text_key=exact_key(original_headline(ev))))
        found = idx.find(ev, None, sig)
        if found is not None:
            idx.absorb(found, ev, sig)
        else:
            idx.add(StoryGroup(event=ev, company=None, signature=sig, text_key=exact_key(original_headline(ev))))
    assert [(g.event.url, len(g.coverage)) for g in idx.groups] == [
        (g.event.url, len(g.coverage)) for g in naive_groups
    ]
    assert len(idx.groups) == 2
    assert idx.groups[0].coverage and idx.groups[0].coverage[0]["url"] == "https://example.com/nuevo"
    assert idx.groups[1].coverage == []


def test_deep_scan_cost_stays_near_linear(monkeypatch):
    # El coste se mide en COMPARACIONES (candidatos examinados), no en reloj:
    # es determinista. La versión con perf_counter rompía el coverage gate de
    # main (898,6 ms bajo coverage vs cota 400 ms, CI run 41556544853) sin que
    # cambiara el trabajo real: el reloj depende de la instrumentación, las
    # comparaciones no.
    common = [f"common{i}" for i in range(500)]
    rnd = random.Random(11)

    def headline(i):
        toks = rnd.sample(common, 4) + [f"hist{i}x{j}" for j in range(rnd.randint(2, 5))]
        rnd.shuffle(toks)
        return " ".join(toks)

    titles = []
    for i in range(2000):
        if titles and rnd.random() < 0.15:
            titles.append(rnd.choice(titles) + f" update{i}")
        else:
            titles.append(headline(i))
    events = [_event(i, title, minutes=17) for i, title in enumerate(titles)]

    import app.services.news_story_cluster as cluster

    calls = 0
    real_same_story = cluster.same_story

    def counting(*args):
        nonlocal calls
        calls += 1
        return real_same_story(*args)

    monkeypatch.setattr(cluster, "same_story", counting)
    result = _indexed(events)
    # Lista plana medida con ESTE mismo generador (2026-11-03): 1.881.589
    # comparaciones, O(n²). Índice: 59.726 (~30 por evento, ~lineal). La cota
    # deja holgura 1,7x para ajustes del índice; una regresión al barrido
    # plano la superaría 18 veces.
    assert calls < 100_000, f"candidatos examinados: {calls}"
    assert len(result) > 1500


class TestRamaRafagaWireIndice:
    """Deuda A5 (auditoría #6800): la rama wire de StoryClusterIndex.find
    (líneas del `if wire_key is not None ... _wire_pair_allowed`) solo se
    ejercita de verdad cuando las firmas por tokens son DISJUNTAS: si hay
    solape, same_story gana antes y la rama wire no se prueba. Caso real
    dry-run 3-dic-2026: la misma nota de agencia en idiomas sin tokens
    latinos compartidos (ES/HU)."""

    ES = "Resultados del tercer trimestre superan las previsiones"
    HU = "A harmadik negyedeves eredmenyek felulmultak a varakozasokat"
    EN2 = "Third quarter results beat the forecasts"

    def _company(self) -> Company:
        return Company(
            id=7, ticker="ACME", name="Acme Corp", exchange="NASDAQ",
            currency="USD", company_type="holding", valuation_model="unassigned",
        )

    def _wire_event(self, title: str, date: datetime) -> NewsEvent:
        return NewsEvent(
            tenant_id=1, company_id=7, title=title, source="Business Wire",
            url=f"https://example.com/{abs(hash(title))}", date=date,
            metadata_={"connector": "rss", "date_source": "source"},
        )

    def _visibles(self, events, company) -> int:
        idx = StoryClusterIndex()
        visibles = 0
        for ev in events:
            sig = event_signature(ev, company)
            group = idx.find(ev, company, sig)
            if group is not None:
                idx.absorb(group, ev, sig)
            else:
                idx.add(StoryGroup(event=ev, company=company, signature=sig,
                                   text_key=exact_key(original_headline(ev))))
                visibles += 1
        return visibles

    def test_firmas_disjuntas_misma_rafaga_wire_una_fila(self):
        company = self._company()
        base = NOW.replace(hour=20, minute=14, second=0, microsecond=0)
        ev_es, ev_hu = self._wire_event(self.ES, base), self._wire_event(self.HU, base)
        sig_es, sig_hu = event_signature(ev_es, company), event_signature(ev_hu, company)
        # Precondición: sin tokens compartidos, same_story no puede unirlas;
        # si agrupa es SOLO por la rama wire del índice.
        assert sig_es.isdisjoint(sig_hu)
        assert not same_story(sig_es, sig_hu, ev_es.date, ev_hu.date)
        assert self._visibles([ev_es, ev_hu], company) == 1

    def test_firmas_disjuntas_ambas_inglesas_no_agrupa(self):
        """La guarda #6803 también muerde en el índice: una agencia publica
        como mucho una versión inglesa por nota; dos titulares inglés-densos
        disjuntos en la misma ráfaga son notas distintas."""
        company = self._company()
        base = NOW.replace(hour=20, minute=14, second=0, microsecond=0)
        ev_en = self._wire_event("Quarterly revenue rises above expectations", base)
        ev_en2 = self._wire_event(self.EN2, base)
        sig_en, sig_en2 = event_signature(ev_en, company), event_signature(ev_en2, company)
        assert sig_en.isdisjoint(sig_en2)
        assert self._visibles([ev_en, ev_en2], company) == 2


class TestIdentidadTransitiva:
    """La copia absorbida sigue identificando a su historia: una tercera
    copia idéntica a ella —o reescrita desde ella— no vuelve a pintarse
    aunque ya no se parezca al representante visible."""

    def _ev(self, title, url, *, hours_ago=0):
        return NewsEvent(
            tenant_id=1, company_id=None, title=title, source="rss",
            url=url, date=NOW - timedelta(hours=hours_ago),
            metadata_={"connector": "rss", "date_source": "source"},
        )

    def test_url_de_la_absorbida_absorbe_su_republicacion(self):
        events = [
            self._ev("acme wins satellite contract rural broadband network",
                     "https://a.example/1"),
            self._ev("acme wins satellite contract rural broadband towns",
                     "https://b.example/story-2", hours_ago=1),
            # Misma URL que la absorbida (con tracking), titular nuevo y
            # fuera de la ventana de 48 h del representante.
            self._ev("quarterly outlook raised strong demand regions",
                     "https://www.b.example/story-2?utm_source=feed", hours_ago=72),
        ]
        assert _indexed(events) == [("https://a.example/1", 2)]
        assert _naive(events) == [("https://a.example/1", 2)]

    def test_cadena_de_firma_a_b_c(self):
        events = [
            self._ev("acme wins deal rural fiber towns", "https://a.example/1"),
            self._ev("acme wins deal rural fiber schools", "https://b.example/2", hours_ago=1),
            # Se parece a B absorbida; contra A el solape no llega.
            self._ev("deal rural fiber schools clinics roads", "https://c.example/3", hours_ago=2),
        ]
        assert _indexed(events) == [("https://a.example/1", 2)]
        assert _naive(events) == [("https://a.example/1", 2)]

    def test_titular_literal_contra_fecha_del_miembro(self):
        events = [
            self._ev("acme wins satellite contract rural broadband network",
                     "https://a.example/1"),
            self._ev("acme wins satellite contract rural broadband towns",
                     "https://b.example/2", hours_ago=47),
            # Literal de B a 2 h de B, pero a 49 h del representante.
            self._ev("acme wins satellite contract rural broadband towns",
                     "https://c.example/3", hours_ago=49),
        ]
        assert _indexed(events) == [("https://a.example/1", 2)]
        assert _naive(events) == [("https://a.example/1", 2)]

    def test_url_distinta_de_la_absorbida_no_junta(self):
        events = [
            self._ev("acme wins satellite contract rural broadband network",
                     "https://a.example/1"),
            self._ev("acme wins satellite contract rural broadband towns",
                     "https://b.example/story-2", hours_ago=1),
            self._ev("quarterly outlook raised strong demand regions",
                     "https://b.example/story-3", hours_ago=72),
        ]
        assert len(_indexed(events)) == 2
        assert len(_naive(events)) == 2


class TestIdentidadUrlSinAmbito:
    """La URL canónica exacta es identidad del artículo, no similitud:
    no lleva ámbito de empresa ni de carril. El mismo artículo atribuido
    a dos tickers (historia de dos empresas ingerida una vez por empresa)
    o servido en macro y en empresa se pintaba dos veces en «Todas» con
    el titular reescrito; el frontend solo lo cazaba si ambas copias
    caían en la misma página. Titular/firma siguen con ámbito."""

    NVDA = Company(
        id=11, ticker="NVDA", name="NVIDIA", exchange="NASDAQ",
        currency="USD", company_type="holding", valuation_model="unassigned",
    )
    MSFT = Company(
        id=12, ticker="MSFT", name="Microsoft", exchange="NASDAQ",
        currency="USD", company_type="holding", valuation_model="unassigned",
    )

    def _ev(self, title, url, company, *, lane=None, hours_ago=0, source="rss"):
        md = {"connector": "rss", "date_source": "source"}
        if lane:
            md["news_lane"] = lane
        return NewsEvent(
            tenant_id=1,
            company_id=company.id if company else None,
            title=title, source=source, url=url,
            date=NOW - timedelta(hours=hours_ago), metadata_=md,
        )

    def _visibles(self, pairs):
        """(grupos visibles, coberturas) con índice y con lineal: iguales."""
        idx = StoryClusterIndex()
        naive: list[StoryGroup] = []
        for event, company in pairs:
            sig = event_signature(event, company)
            group = idx.find(event, company, sig)
            if group is not None:
                idx.absorb(group, event, sig)
            else:
                idx.add(StoryGroup(
                    event=event, company=company, signature=sig,
                    text_key=exact_key(original_headline(event)),
                    url_key=canonical_url_key(event.url),
                ))
            group = find_group(naive, event, company, sig)
            if group is not None:
                absorb(group, event, sig)
            else:
                naive.append(StoryGroup(
                    event=event, company=company, signature=sig,
                    text_key=exact_key(original_headline(event)),
                    url_key=canonical_url_key(event.url),
                ))
        indexed = [(g.event.url, len(g.coverage)) for g in idx.groups]
        linear = [(g.event.url, len(g.coverage)) for g in naive]
        assert indexed == linear
        return indexed

    def test_misma_url_otra_empresa_titular_reescrito_una_fila(self):
        pairs = [
            (self._ev("nvidia microsoft expand cloud partnership datacenters",
                      "https://example.com/noticia/alianza-123", self.NVDA), self.NVDA),
            # Mismo artículo, otra atribución y titular sin solape útil.
            (self._ev("azure capacity grows new regions announced today",
                      "https://www.example.com/noticia/alianza-123?utm_source=feed",
                      self.MSFT, hours_ago=1, source="otro"), self.MSFT),
        ]
        assert self._visibles(pairs) == [("https://example.com/noticia/alianza-123", 1)]

    def test_misma_url_macro_y_empresa_una_fila(self):
        pairs = [
            (self._ev("fed officials signal patience rate path ahead",
                      "https://example.com/macro/fed-9", None, lane="macro"), None),
            (self._ev("treasury yields slip after central bank remarks",
                      "https://m.example.com/macro/fed-9.html",
                      self.NVDA, hours_ago=2), self.NVDA),
        ]
        assert len(self._visibles(pairs)) == 1

    def test_url_de_absorbida_absorbe_copia_de_otra_empresa(self):
        pairs = [
            (self._ev("acme wins satellite contract rural broadband network",
                      "https://a.example/1", self.NVDA), self.NVDA),
            (self._ev("acme wins satellite contract rural broadband towns",
                      "https://b.example/story-2", self.NVDA, hours_ago=1), self.NVDA),
            # Idéntica a la absorbida, atribuida a otra empresa y lejos
            # del representante en titular y en fecha.
            (self._ev("quarterly outlook raised strong demand regions",
                      "https://amp.b.example/story-2/amp",
                      self.MSFT, hours_ago=72), self.MSFT),
        ]
        assert self._visibles(pairs) == [("https://a.example/1", 2)]

    def test_url_distinta_entre_empresas_no_junta(self):
        # Parámetro identificador distinto = artículo distinto, aunque
        # el titular plantilla se parezca entre empresas.
        pairs = [
            (self._ev("quarterly outlook raised strong demand regions",
                      "https://example.com/noticia?id=1", self.NVDA), self.NVDA),
            (self._ev("quarterly outlook raised strong demand regions",
                      "https://example.com/noticia?id=2",
                      self.MSFT, hours_ago=1), self.MSFT),
        ]
        assert len(self._visibles(pairs)) == 2

    def test_raiz_sin_parametros_entre_empresas_no_junta(self):
        pairs = [
            (self._ev("historia enlazada portada del medio",
                      "https://example.com/", self.NVDA), self.NVDA),
            (self._ev("otra historia enlazada portada distinta",
                      "https://www.example.com/", self.MSFT, hours_ago=1), self.MSFT),
        ]
        assert len(self._visibles(pairs)) == 2

    def test_variantes_de_presentacion_misma_clave(self):
        base = canonical_url_key("https://example.com/noticia/123")
        for variant in (
            "https://www.example.com/noticia/123/",
            "https://m.example.com/noticia/123.html",
            "https://mobile.example.com/noticia/123.htm",
            "https://amp.example.com/noticia/123/amp",
            "https://example.com/noticia/123.amp",
            "https://example.com/noticia/123/amp.html",
            "https://example.com/noticia/123/index.html",
            "http://example.com/noticia/123?utm_source=x&fbclid=y",
        ):
            assert canonical_url_key(variant) == base, variant
        # Percent-encoding es presentación, no otro artículo.
        assert canonical_url_key(
            "https://example.com/noticia%20uno"
        ) == canonical_url_key("https://example.com/noticia uno")
        # «m.com» es un dominio registrable, no presentación de «com».
        assert canonical_url_key("https://m.com/noticia/1") == "m.com/noticia/1"
        # Raíz con parámetro identificador sí identifica (WordPress ?p=);
        # sin parámetros sigue sin identificar.
        assert canonical_url_key("https://example.com/?p=123&utm_source=x") == "example.com/?p=123"
        assert canonical_url_key("https://example.com/?p=124") != "example.com/?p=123"
        assert canonical_url_key("https://example.com/") == ""


class TestCierreTransitivoPuente:
    """Una copia puente casa con dos grupos ya visibles a la vez (URL de
    uno, titular/firma del otro): deben fundirse en una sola historia.
    Absorberla solo en el primer grupo dejaba el segundo pintado como
    duplicado (re-test producción 308a2adc)."""

    def _ev(self, title, url, *, hours_ago=0):
        return NewsEvent(
            tenant_id=1, company_id=None, title=title, source="rss",
            url=url, date=NOW - timedelta(hours=hours_ago),
            metadata_={"connector": "rss", "date_source": "source"},
        )

    def test_puente_url_y_titular_funde_ambos_grupos(self):
        events = [
            self._ev("acme wins satellite contract rural broadband network",
                     "https://a.example/1"),
            self._ev("quarterly outlook raised strong demand regions",
                     "https://b.example/2", hours_ago=1),
            # Puente: URL del primer grupo, titular literal del segundo.
            self._ev("quarterly outlook raised strong demand regions",
                     "https://www.a.example/1?utm_source=feed", hours_ago=2),
        ]
        assert _indexed(events) == [("https://a.example/1", 2)]
        assert _naive(events) == [("https://a.example/1", 2)]

    def test_puente_firma_y_firma_funde_ambos_grupos(self):
        events = [
            self._ev("acme wins satellite contract rural broadband network",
                     "https://a.example/1"),
            self._ev("acme expands fiber coverage schools clinics hospitals",
                     "https://b.example/2", hours_ago=1),
            # Reescritura que conserva la firma de ambas: A y B entre sí
            # solo comparten «acme» y no se agrupaban.
            self._ev("acme wins satellite contract rural fiber coverage schools clinics",
                     "https://c.example/3", hours_ago=2),
        ]
        assert _indexed(events) == [("https://a.example/1", 2)]
        assert _naive(events) == [("https://a.example/1", 2)]

    def test_identidad_del_grupo_fundido_sigue_absorbiendo(self):
        events = [
            self._ev("acme wins satellite contract rural broadband network",
                     "https://a.example/1"),
            self._ev("quarterly outlook raised strong demand regions",
                     "https://b.example/story-2", hours_ago=1),
            self._ev("quarterly outlook raised strong demand regions",
                     "https://www.a.example/1?utm_source=feed", hours_ago=2),
            # Republicación de la URL del grupo fundido, titular nuevo y
            # fuera de ventana: la identidad fundida sigue casando.
            self._ev("board approves share repurchase program investors",
                     "https://amp.b.example/story-2/amp", hours_ago=72),
        ]
        assert _indexed(events) == [("https://a.example/1", 3)]
        assert _naive(events) == [("https://a.example/1", 3)]

    def test_sin_puente_las_historias_distintas_no_se_funden(self):
        events = [
            self._ev("acme wins satellite contract rural broadband network",
                     "https://a.example/1"),
            self._ev("quarterly outlook raised strong demand regions",
                     "https://b.example/2", hours_ago=1),
            # Casa solo con el primer grupo: el segundo sigue visible.
            self._ev("acme wins satellite contract rural broadband towns",
                     "https://c.example/3", hours_ago=2),
            self._ev("board approves share repurchase program investors",
                     "https://d.example/4", hours_ago=3),
        ]
        assert _indexed(events) == [
            ("https://a.example/1", 1),
            ("https://b.example/2", 0),
            ("https://d.example/4", 0),
        ]
        assert _naive(events) == _indexed(events)
