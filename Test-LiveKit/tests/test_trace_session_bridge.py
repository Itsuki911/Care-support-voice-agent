import json

import trace_session_bridge as bridge
from unittest.mock import MagicMock


def test_local_conversation_requires_exact_session_id(tmp_path, monkeypatch):
    report = tmp_path / "export" / "evaluation_reports" / "run"
    report.mkdir(parents=True)
    (report / "session_input.json").write_text(json.dumps({"session_id": "room-123", "room_name": "room", "turns": [{"role": "user", "content": "hello"}]}), encoding="utf-8")
    monkeypatch.setattr(bridge, "REPO_ROOT", tmp_path)
    assert bridge._fallback_local_conversation("room-123")[0]["content"] == "hello"
    assert bridge._fallback_local_conversation("room-456") == []


def test_evaluation_annotation_uses_database(monkeypatch):
    connection = MagicMock()
    cursor = connection.cursor.return_value.__enter__.return_value
    cursor.fetchone.return_value = [None]
    monkeypatch.setattr(bridge, "_dsn", lambda: "test")
    monkeypatch.setattr(bridge.psycopg, "connect", lambda *args, **kwargs: connection)
    connection.__enter__.return_value = connection
    result = bridge.add_annotation({"target_type": "evaluation", "target_id": "session:s1", "comment": "review"})
    assert result["target_type"] == "evaluation"
    assert result["target_id"] == "session:s1"
    assert cursor.execute.call_args_list[-1].args[1][1:3] == ("evaluation", "session:s1")
    connection.commit.assert_called_once()
