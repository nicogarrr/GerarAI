"""Keep issuer place filtering exact while reusing its compiled rules."""

from app.services import news_relevance


def test_place_rules_reuse_term_not_headline_or_result():
    news_relevance._place_patterns.cache_clear()
    try:
        strip = news_relevance._strip_place_mentions
        assert strip("Brookfield, WI", ["Brookfield"]).strip() == ""
        initial = news_relevance._place_patterns.cache_info()
        assert initial.misses == 1
        assert strip("Brookfield, in talks over a merger", ["Brookfield"]) == (
            "Brookfield, in talks over a merger"
        )
        assert strip("Brookfield Corporation publishes its filing", ["Brookfield"]) == (
            "Brookfield Corporation publishes its filing"
        )
        assert strip("Santander, Cantabria", ["Santander"]).strip() == ""
        after = news_relevance._place_patterns.cache_info()
        assert after.hits == 2
        assert after.currsize == 2
    finally:
        news_relevance._place_patterns.cache_clear()


def test_place_rules_preserve_case_sensitive_and_insensitive_forms():
    strip = news_relevance._strip_place_mentions
    assert strip("BROOKFIELD — City council meets", ["Brookfield"]).strip() == "City council meets"
    assert strip("Brookfield — Corporation files", ["Brookfield"]) == "Brookfield — Corporation files"
    assert strip("El Ebro se desborda", ["Ebro"]).strip() == "El"
    assert strip("Ebro Foods presenta resultados", ["Ebro"]) == "Ebro Foods presenta resultados"
