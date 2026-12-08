"""POST /api/options/monte-carlo: validacion estricta, limites y coherencia con Black-Scholes."""
from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.testclient import TestClient

from app.api.routes.options_mc import router
from app.services.options_education import Inputs, european_price
from main import request_validation_error_handler

app = FastAPI()
# Mismo manejador de 422 que produccion (NaN/Infinity no deben acabar en 500).
app.add_exception_handler(RequestValidationError, request_validation_error_handler)
app.include_router(router, prefix="/api/options")
client = TestClient(app)
URL = "/api/options/monte-carlo"
BASE = {"style": "european", "kind": "call", "spot": 100, "strike": 100, "years": 1,
        "rate": 0.03, "dividend_yield": 0.01, "volatility": 0.2, "paths": 40000, "seed": 5}


def post(**kw):
    return client.post(URL, json={**BASE, **kw})


def test_route_is_mounted_in_the_real_app_and_openapi():
    import main
    assert "post" in main.app.openapi()["paths"]["/api/options/monte-carlo"]


def test_european_returns_ci_bs_reference_and_disclaimer():
    r = post()
    assert r.status_code == 200
    b = r.json()
    bs = european_price(Inputs(100, 100, 1, 0.03, 0.01, 0.2, "call"))
    assert b["bs_price"] == pytest.approx(bs)
    assert b["ci_low"] < bs < b["ci_high"] and b["bs_inside_ci"] is True
    assert b["ci_low"] < b["price"] < b["ci_high"]
    assert b["paths"] == 40000 and b["seed"] == 5 and b["style"] == "european"
    assert "educativa" in b["disclaimer"].lower() and "no es un precio de mercado" in b["disclaimer"].lower()


def test_same_seed_same_answer():
    assert post().json() == post().json()


def test_asian_has_no_bs_reference():
    b = post(style="asian", steps=12).json()
    assert b["bs_price"] is None and b["bs_inside_ci"] is None and b["price"] > 0


def test_barrier_works_and_requires_its_fields():
    ok = post(style="barrier", barrier=130, barrier_type="up", knock="out", steps=20)
    assert ok.status_code == 200 and ok.json()["bs_price"] is None
    assert post(style="barrier").status_code == 422
    assert post(style="barrier", barrier=130, barrier_type="up").status_code == 422
    assert post(style="european", barrier=130).status_code == 422
    assert post(style="barrier", barrier=90, barrier_type="up", knock="out").status_code == 422


@pytest.mark.parametrize("patch", [
    {"spot": 0}, {"spot": -1}, {"strike": 0}, {"years": -0.1}, {"years": 31},
    {"volatility": -0.1}, {"volatility": 5.1}, {"rate": 1.5}, {"rate": -0.6},
    {"dividend_yield": -0.1}, {"dividend_yield": 1.1},
    {"paths": 0}, {"paths": 200_002}, {"paths": 1001.5}, {"paths": "1000"}, {"paths": True},
    {"paths": 1001}, {"seed": -1}, {"seed": 2**32}, {"steps": 0}, {"steps": 367},
    {"kind": "straddle"}, {"style": "lookback"}, {"extra": 1}, {"spot": "NaN"}, {"spot": "100"}, {"strike": "100"}, {"volatility": "0.2"}, {"spot": True},
])
def test_rejects_bad_inputs(patch):
    assert post(**patch).status_code == 422


def test_cell_cap_is_422_not_500():
    r = post(style="asian", steps=366, paths=200_000)
    assert r.status_code == 422


def test_non_json_body_and_get_are_rejected():
    assert client.post(URL, content="x").status_code == 422
    assert client.get(URL).status_code == 405


@pytest.mark.parametrize("raw", ["NaN", "Infinity", "-Infinity"])
def test_non_finite_json_numbers_are_rejected(raw):
    body = (
        '{"style":"european","kind":"call","spot":' + raw
        + ',"strike":100,"years":1,"rate":0.03,"volatility":0.2}'
    )
    r = client.post(URL, content=body, headers={"content-type": "application/json"})
    assert r.status_code == 422


def test_notice_in_response_and_discrete_barrier_warning():
    assert "no precio de mercado" in post().json()["notice"].lower()
    assert "discreta" not in post().json()["notice"].lower()
    b = post(style="barrier", barrier=130, barrier_type="up", knock="out", steps=10).json()
    assert "discreta" in b["notice"].lower() and "no precio de mercado" in b["notice"].lower()


def test_route_forwards_every_option_to_the_engine(monkeypatch):
    import app.api.routes.options_mc as route
    from app.services.options_mc import MCResult

    seen = {}

    def spy(name):
        def fake(x, **kw):
            seen[name] = kw
            return MCResult(1.0, 0.1, 0.8, 1.2, kw["paths"], kw["seed"])
        return fake

    for name in ("mc_european", "mc_asian", "mc_barrier"):
        monkeypatch.setattr(route, name, spy(name))
    common = {"paths": 1234, "seed": 77, "antithetic": False}
    assert post(style="european", **common).status_code == 200
    assert seen["mc_european"] == common
    assert post(style="asian", steps=12, **common).status_code == 200
    assert seen["mc_asian"] == {**common, "steps": 12}
    assert post(style="barrier", barrier=130, barrier_type="up", knock="in", steps=9, **common).status_code == 200
    assert seen["mc_barrier"] == {**common, "steps": 9, "barrier": 130, "barrier_type": "up", "knock": "in"}
    assert post(style="barrier", barrier=80, barrier_type="down", knock="out", steps=5, **common).status_code == 200
    assert seen["mc_barrier"]["barrier_type"] == "down" and seen["mc_barrier"]["knock"] == "out"
    assert post(style="european", paths=1234, seed=77).status_code == 200
    assert seen["mc_european"]["antithetic"] is True


def test_asian_notice_says_the_average_is_discrete():
    notice = post(style="asian", steps=8).json()["notice"].lower()
    assert "promedio aritmetico discreto" in notice
