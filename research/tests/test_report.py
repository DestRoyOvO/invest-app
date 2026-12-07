"""The published report against the published numbers."""

import json
from pathlib import Path

import pytest

from mlrank.report import num, pct, render_report, t_of
from mlrank.run import dump_long_term

REPO = Path(__file__).resolve().parents[2]


def test_numbers_print_without_a_signed_zero():
    assert num(-0.0003) == "0.000"
    assert num(0.0423) == "+0.042" and num(-0.0178) == "-0.018"
    assert num(0.76163, 2, False) == "0.76"
    assert pct(-0.00004, 2, True) == "0.00%"
    assert pct(0.0717, 1, True) == "+7.2%" and pct(-0.564) == "-56.4%"
    assert num(None) == "n/a" and pct(None) == "n/a"


def test_no_t_statistic_is_printed_for_a_handful_of_dates():
    assert t_of({"dates": 2, "t": -9.26}) == "n/a"
    assert t_of({"dates": 11, "t": 0.71}) == "+0.71"


def test_long_term_file_keeps_one_line_per_constituent():
    data = {"asOf": "2026-11-10", "risk": {"quintiles": [1, 2]}, "candidates": [{"symbol": "A", "name": "Estée", "volatility": 0.2}, {"symbol": "B", "name": "B Corp", "volatility": 0.3}]}
    text = dump_long_term(data)
    assert json.loads(text) == data
    assert text.endswith("\n  ]\n}\n")
    assert '    {"symbol": "A", "name": "Estée", "volatility": 0.2},\n' in text


def test_committed_report_is_what_the_generator_prints_for_the_committed_files():
    evidence_path = REPO / "lib" / "ml-research.json"
    if not evidence_path.exists():
        pytest.skip("lib/ml-research.json has not been generated")
    evidence = json.loads(evidence_path.read_text(encoding="utf-8"))
    long_term = json.loads((REPO / "lib" / "long-term.json").read_text(encoding="utf-8"))
    report = (REPO / "docs" / "ml-model.md").read_text(encoding="utf-8").replace("\r\n", "\n")
    assert report == render_report(evidence, long_term)
