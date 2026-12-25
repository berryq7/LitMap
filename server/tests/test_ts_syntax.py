"""Parity tests: server/ts_syntax.py must match core.js checkTsSyntax/generateTsOffline."""

import json
from pathlib import Path

import pytest

from server import ts_syntax

FIXTURE = Path(__file__).parent / "fixtures" / "ts_syntax_parity.json"


@pytest.fixture(scope="module")
def js():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def test_check_ts_syntax_parity(js):
    assert js["checkTs"]
    for ts, expected in js["checkTs"].items():
        assert ts_syntax.check_ts_syntax(ts) == expected, ts


def test_generate_ts_offline_parity(js):
    assert js["genTs"]
    for question, expected in js["genTs"].items():
        assert ts_syntax.generate_ts_offline(question) == expected, question


def test_standard_double_parens_is_ok():
    res = ts_syntax.check_ts_syntax('TS=(("urban green" OR "green space") AND ("bird*" OR "avian"))')
    assert res["ok"] is True and res["issues"] == []


def test_untagged_top_level_group_is_rejected():
    res = ts_syntax.check_ts_syntax('TS=("a" OR "b") AND ("c" OR "d")')
    assert res["ok"] is False
    assert any("Untagged group" in i for i in res["issues"])
