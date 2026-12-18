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
