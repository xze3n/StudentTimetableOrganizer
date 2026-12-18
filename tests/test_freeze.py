"""The app path and settings must match the Week 12 freeze (eval/frozen.json).

If this fails, a file on the app path changed after the freeze. Either undo the
change, or, for a bug fix found on the development set, freeze again with
``python -m eval.freeze --rag <variant> --note "<why>"`` and say why in the
notes. Never re-freeze because of held-out results.
"""

from eval import freeze


def test_app_path_matches_the_freeze():
    assert freeze.FROZEN.exists(), "run python -m eval.freeze before the held-out evaluation"
    assert freeze.changes() == []


def test_hashes_ignore_line_endings(tmp_path, monkeypatch):
    (tmp_path / "agent").mkdir()
    monkeypatch.setattr(freeze, "ROOT", tmp_path)
    monkeypatch.setattr(freeze, "APP_PATH", ["agent/*.py"])
    (tmp_path / "agent" / "a.py").write_bytes(b"x = 1\r\ny = 2\r\n")
    crlf = freeze.file_hashes()
    (tmp_path / "agent" / "a.py").write_bytes(b"x = 1\ny = 2\n")
    assert freeze.file_hashes() == crlf
    (tmp_path / "agent" / "a.py").write_bytes(b"x = 1\ny = 3\n")
    assert freeze.file_hashes() != crlf


def test_heldout_needs_the_flag_and_an_unchanged_app_path(monkeypatch, capsys):
    from eval import agent

    assert agent.main(["eval/golden/heldout.jsonl"]) == 2
    monkeypatch.setattr(freeze, "changes", lambda: ["changed: agent/agent.py"])
    assert agent.main(["eval/golden/heldout.jsonl", "--i-am-week-13"]) == 2
    assert "changed: agent/agent.py" in capsys.readouterr().err


def test_heldout_run_uses_the_frozen_settings(monkeypatch):
    from eval import agent

    seen = {}
    monkeypatch.setattr(freeze, "changes", lambda: [])

    class NoModel:
        def __init__(self, model):
            seen["model"] = model
            self.model = model

        def available(self):
            return False

    monkeypatch.setattr(agent, "LLM", NoModel)
    assert agent.main(["eval/golden/heldout.jsonl", "--i-am-week-13", "--model", "other"]) == 1
    assert seen["model"] == freeze.load_frozen()["settings"]["chat_model"]
