from types import SimpleNamespace

import pytest

from app.core.rate_limit import _limit_for, _tier_for


@pytest.mark.parametrize("suffix", ["upload", "23/version", "23/fork", "23/adopt", "23/sync", "23/corrections/check"])
def test_community_processing_has_an_independent_minute_budget(suffix):
    settings = SimpleNamespace(rate_limit_expensive_requests_per_minute=20,
                               rate_limit_requests_per_minute=300, is_local_environment=False)
    path = f"/api/community-theses/{suffix}"
    assert _tier_for(path, "POST") == _tier_for(path + "/", "POST") == "community_processing"
    assert _limit_for(settings, path, "POST") == 20
    assert _tier_for(path, "DELETE") == "standard"
    assert _tier_for("/api/community-theses/23/comments") == "standard"
    assert _tier_for("/api/unrelated/23/adopt") == "standard"
