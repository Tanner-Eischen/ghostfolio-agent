"""Diagnostics cannot select low-scoring completions or modify primary results."""

from copy import deepcopy
import pytest

from evals import retry_interruptions as retry


def setup_panel(monkeypatch):
    primary = {"id": "failure", "repeat": 0, "model": "same", "error": "ProviderError"}
    missed = {"id": "wrong", "repeat": 0, "model": "same", "turns": [{"verified": False}]}
    fixed = [{"id": r["id"], "questions": ["A synthetic question"]} for r in (primary, missed)]
    monkeypatch.setattr(retry.campaign, "PANELS", ("controls",))
    monkeypatch.setattr(retry.campaign, "read_cases", lambda name: fixed)
    monkeypatch.setattr(retry.campaign, "manifest", lambda *a: {"source": "frozen"})
    monkeypatch.setattr(
        retry, "summarize", lambda path: {"study": {"source": "frozen"}, "rows": [primary, missed]}
    )
    return primary


def test_only_interrupted_trials_are_eligible(monkeypatch, tmp_path):
    original = setup_panel(monkeypatch)
    expected = deepcopy(original)
    targets = list(retry.diagnostic_targets(tmp_path, {}))
    assert len(targets) == 1 and targets[0][1] is original and targets[0][-1] == 1
    key = retry.identity("controls", original)
    assert list(retry.diagnostic_targets(tmp_path, {key: [original]}))[0][-1] == 2
    assert not list(retry.diagnostic_targets(tmp_path, {key: [original, original]}))
    assert not list(retry.diagnostic_targets(tmp_path, {key: [{"turns": [{"verified": False}]}]}))
    assert original == expected


def test_diagnostics_refuse_changed_study(monkeypatch, tmp_path):
    setup_panel(monkeypatch)
    monkeypatch.setattr(retry.campaign, "manifest", lambda *a: {"source": "different"})
    with pytest.raises(ValueError, match="Study changed"):
        list(retry.diagnostic_targets(tmp_path, {}))
