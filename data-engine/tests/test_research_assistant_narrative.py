from app.services.research_assistant_narrative import _validated_sentences


def test_rejects_uncited_and_unattributed_claims():
    cites = [{"id": "news_event:1", "kind": "news_event", "excerpt": "344 satellites", "as_of": "2026-09-24"}]
    out = _validated_sentences({"sentences": [
        {"body": "La ITU aprobó 344 satélites.", "citation_ids": ["news_event:1"]},
        {"body": "Según un titular, 344 satélites.", "citation_ids": ["news_event:1"]},
        {"body": "Según un titular, 345 satélites.", "citation_ids": ["news_event:1"]},
        {"body": "Según un titular, 344 satélites.", "citation_ids": ["financial_fact:42"]},
    ]}, cites)
    assert out == []  # Even matching numbers do not verify a paraphrase.
    assert _validated_sentences({"sentences": [
        {"body": "344 satellites", "citation_ids": ["news_event:1"]},
    ]}, cites)[0]["body"] == "344 satellites"


def test_synthesis_retains_partial_retrieval_warning_in_answer_and_limits(monkeypatch):
    import asyncio
    import json
    from types import SimpleNamespace

    from app.llm import LLMResponse, Message, Usage
    from app.services import research_assistant_narrative as narrative

    monkeypatch.setattr(narrative, 'BudgetController', lambda: SimpleNamespace(
        can_spend=lambda *_: True, estimate_cost_eur=lambda *_: 0, record=lambda *_: None,
    ))
    warning = 'La búsqueda documental fue parcial; se consultaron las fuentes restantes.'
    excerpt = 'El documento registró la solicitud de espectro de ASTS ante el regulador.'
    citation = dict(id='document_chunk:1', kind='document_chunk', excerpt=excerpt, is_primary=True)
    baseline = dict(status='answered', mode='guide', citations=[citation], answer=warning,
                    sections=[dict(key='insufficient_data', body=warning, citation_ids=[])], missing_data=[warning])

    class Provider:
        name = 'stub'

        async def complete(self, _):
            body = json.dumps({'sentences': [{'body': excerpt, 'citation_ids': [citation['id']]}]})
            return LLMResponse(message=Message('assistant', body), usage=Usage(), model='stub', provider='stub')

    result = asyncio.run(narrative.synthesize(
        None, SimpleNamespace(mode='guide', question='¿Qué se sabe del espectro?'), baseline, provider=Provider()
    ))
    assert excerpt in result['answer']
    assert result['answer'].count(warning) == 1
    assert warning in result['sections'][-1]['body']
    assert result['missing_data'] == [warning]


def test_guide_uses_relevant_lenses_in_one_call_without_changing_citation_scope(monkeypatch):
    import asyncio
    import json
    from types import SimpleNamespace

    from app.llm import LLMResponse, Message, Usage
    from app.services import research_assistant_narrative as narrative

    monkeypatch.setattr(narrative, "get_settings", lambda: SimpleNamespace(expert_team_enabled=True))
    monkeypatch.setattr(narrative, "BudgetController", lambda: SimpleNamespace(
        can_spend=lambda *_: True, estimate_cost_eur=lambda *_: 0, record=lambda *_: None,
    ))
    excerpt = "El informe describe un riesgo de dilución por nuevas emisiones."
    row = dict(id="document_chunk:11", kind="document_chunk", excerpt=excerpt, is_primary=True)
    warning = "Las fuentes de este ticket pueden ser parciales."
    baseline = dict(status="answered", mode="guide", citations=[row], answer=warning,
                    sections=[dict(key="insufficient_data", body=warning, citation_ids=[])],
                    missing_data=[warning], review_id=14, writeback=False)
    payload = SimpleNamespace(mode="guide", question="¿Qué riesgos y valoración aparecen en este ticket?",
                              ticker="ASTS", review_id=14, history=[])
    requests = []

    class Provider:
        name = "stub"

        async def complete(self, request):
            requests.append(request)
            outcome = {"sentences": [
                {"body": excerpt, "citation_ids": [row["id"]]},
                {"body": "La dilución ya ocurrió.", "citation_ids": [row["id"]]},
                {"body": excerpt, "citation_ids": ["document_chunk:12"]},
            ]}
            return LLMResponse(message=Message("assistant", json.dumps(outcome)), usage=Usage(),
                               model="stub", provider="stub")

    result = asyncio.run(narrative.synthesize(None, payload, baseline, provider=Provider()))
    assert len(requests) == 1
    assert "Lentes de revisión: Valoración, Riesgos." in requests[0].messages[0].content
    assert json.loads(requests[0].messages[1].content)["citations"] == [row]
    assert result["review_id"] == 14 and result["writeback"] is False
    assert result["citations"] == [row] and result["missing_data"] == [warning]
    assert result["sections"][0]["citation_ids"] == [row["id"]]
    assert "ya ocurrió" not in result["answer"]


def test_principles_or_private_notes_do_not_enable_guide_lenses():
    from app.services.research_assistant_narrative import _expert_lenses

    assert _expert_lenses("¿Qué dice la biblioteca y cuál es mi posición en mi cartera?") == ()


def test_mixed_guide_evidence_is_never_sent_to_the_provider_even_with_experts_enabled(monkeypatch):
    import asyncio
    from types import SimpleNamespace

    from app.services import research_assistant_narrative as narrative

    monkeypatch.setattr(narrative, "get_settings", lambda: SimpleNamespace(expert_team_enabled=True))
    calls = []

    class Provider:
        name = "stub"

        async def complete(self, request):
            calls.append(request)
            raise AssertionError("an editorial passage must not reach synthesis")

    baseline = dict(status="answered", mode="guide", citations=[
        dict(id="document_chunk:11", kind="document_chunk", excerpt="Informe oficial.", is_primary=True),
        dict(id="document_chunk:12", kind="document_chunk", excerpt="Nota privada.", is_primary=False),
    ], answer="Respuesta atribuida", review_id=14, writeback=False)
    payload = SimpleNamespace(mode="guide", question="Analiza las perspectivas y riesgos de ASTS.", ticker="ASTS")
    assert asyncio.run(narrative.synthesize(None, payload, baseline, provider=Provider())) is baseline
    assert calls == []
