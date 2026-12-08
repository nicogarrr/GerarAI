"""UserID (BEA) y key (Census) en query strings: la clave nunca llega al log.

La BEA recibe la clave como ?UserID=... y el Census como ?key=...; el logger
INFO de httpx imprime la URL entera. "key" ya estaba en _SECRET_KEYS; "userid"
se anade por la auditoria de #7199.
"""
import io
import logging

from app.core import log_redaction
from app.core.log_redaction import redact

FAKE = "SYNTH-GUID-00000000-1111-2222-3333-444444444444"


def test_redact_enmascara_userid_de_bea_en_query() -> None:
    url = f"https://apps.bea.gov/api/data/?UserID={FAKE}&method=GetData&TableName=T10101"
    out = redact(f"HTTP Request: GET {url} \"HTTP/1.1 200 OK\"")
    assert FAKE not in out
    assert "UserID=[REDACTED]" in out
    assert "method=GetData" in out and "TableName=T10101" in out


def test_redact_enmascara_key_de_census_en_query() -> None:
    url = f"https://api.census.gov/data/2025/acs/acs1?get=NAME,B01003_001E&for=us:1&key={FAKE}"
    out = redact(f"HTTP Request: GET {url} \"HTTP/1.1 200 OK\"")
    assert FAKE not in out
    assert "key=[REDACTED]" in out
    assert "get=NAME,B01003_001E" in out and "for=us:1" in out


def test_el_filtro_enmascara_userid_en_un_log_real() -> None:
    log_redaction.install()
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    logger = logging.getLogger("synthetic.userid." + str(id(stream)))
    logger.setLevel(logging.DEBUG)
    logger.propagate = False
    logger.addHandler(handler)
    logger.info("GET https://apps.bea.gov/api/data/?UserID=%s&method=GetData", FAKE)
    text = stream.getvalue()
    assert FAKE not in text
    assert "method=GetData" in text
