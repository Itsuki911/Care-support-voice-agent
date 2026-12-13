import importlib
import io
import json
import os
from uuid import uuid4
import wave

from alembic.migration import MigrationContext
from alembic.operations import Operations
from fastapi.testclient import TestClient
import httpx
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from sqlalchemy import create_engine

from evaluations import dataset_api, dataset_runner
from evaluations.dataset_schema import convert_audio, import_rows, read_input, suggest_mapping, validate
from evaluations.dataset_storage import DEFAULT_DRIVE_PARENT, DriveStorage, FOLDER


def silent_wav():
    sink = io.BytesIO()
    with wave.open(sink, "wb") as stream:
        stream.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        stream.writeframes(bytes(3200))
    return sink.getvalue()


@pytest.mark.parametrize("suffix", ["json", "jsonl", "csv", "parquet"])
def test_import_formats(suffix):
    row = {"session_id": "Conversation A", "turn": 1, "transcript": "こんにちは", "audio_file": "a.wav"}
    if suffix == "csv":
        data = ("session_id,turn,transcript,audio_file\nConversation A,1,こんにちは,a.wav\n").encode()
    elif suffix == "parquet":
        sink = pa.BufferOutputStream()
        pq.write_table(pa.Table.from_pylist([{**row, "audio_file": silent_wav()}]), sink)
        data = sink.getvalue().to_pybytes()
    elif suffix == "jsonl":
        data = (json.dumps(row) + "\n").encode()
    else:
        data = json.dumps([row]).encode()

    rows = read_input(f"test.{suffix}", data)
    aid, wav = convert_audio(silent_wav())
    mapped = import_rows(rows, suggest_mapping(list(row)), "ja", {"a.wav": aid},
                         lambda data: convert_audio(data)[0])
    summary, normalized = validate(mapped, "Voice", "stt", {aid: wav}.__getitem__)
    assert summary["status"] == "PASS"
    assert [issue["severity"] for issue in summary["issues"]] == ["WARNING"]
    assert normalized[0]["audio_id"] == aid


def test_unresolved_paths_and_inconsistent_turns():
    rows = [{"conversation_id": "a", "turn_index": 3, "turn_id": "one", "reference_text": "テスト",
             "language": "ja", "audio": "../outside.wav"}]
    mapped = import_rows(rows, suggest_mapping(list(rows[0])), "ja", {}, lambda _: pytest.fail("unexpected decode"))
    summary, _ = validate(mapped, "Voice", "task", lambda _: pytest.fail("unexpected file read"))
    assert summary["status"] == "FAIL"
    assert summary["complete"] == 0
    assert len(summary["issues"]) == 4


def test_drive_destination_requires_limited_access(monkeypatch):
    monkeypatch.delenv("DATASET_DRIVE_PARENT_ID", raising=False)
    events = []

    class Request:
        def __init__(self, response):
            self.response = response

        def execute(self):
            return self.response

    class Files:
        def get(self, *, fileId, **kwargs):
            if fileId == DEFAULT_DRIVE_PARENT:
                return Request({"mimeType": FOLDER, "capabilities": {"canAddChildren": True}})
            return Request({"inheritedPermissionsDisabled": False})

        def list(self, *, q, **kwargs):
            assert DEFAULT_DRIVE_PARENT in q
            return Request({"files": []})

        def create(self, *, body, **kwargs):
            assert body["parents"] == [DEFAULT_DRIVE_PARENT]
            assert body["name"] == "Voice-Agent-Datasets"
            events.append("create")
            return Request({"id": "private-root"})

        def update(self, *, fileId, body, **kwargs):
            assert fileId == "private-root" and body == {"inheritedPermissionsDisabled": True}
            events.append("restrict")
            return Request({**body, "capabilities": {"canShare": True}})

    class Permissions:
        direct_public = False

        def list(self, *, fileId, **kwargs):
            assert fileId == "private-root"
            permission = {"type": "anyone"}
            if not self.direct_public:
                permission["view"] = "metadata"
            events.append("check")
            return Request({"permissions": [permission]})

    storage = DriveStorage.__new__(DriveStorage)
    storage.files = Files()
    storage.permissions = Permissions()
    assert storage.dataset_root() == "private-root"
    assert events == ["create", "restrict", "check"]
    storage.permissions.direct_public = True
    with pytest.raises(ValueError, match="公開権限"):
        storage.dataset_root()


class MemoryDrive:
    def __init__(self):
        self.files = {}
        self.fail = False

    def dataset_root(self):
        return "protected-dataset-root"

    def ensure(self, name, parent=None, data=None, mime=None):
        if self.fail and name == "manifest.json":
            raise OSError("test")
        file_id = f"{parent}/{name}"
        self.files[file_id] = data
        return file_id

    def get(self, file_id):
        return self.files[file_id]


@pytest.fixture()
def service(monkeypatch, tmp_path):
    dsn = os.getenv("DATASET_TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("DATASET_TEST_DATABASE_URL is required for the PostgreSQL integration tests")
    from psycopg import sql
    import psycopg
    schema = f"studio_test_{uuid4().hex}"
    with psycopg.connect(dsn, autocommit=True) as connection:
        connection.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        monkeypatch.setenv("PGOPTIONS", f"-c search_path={schema}")
        monkeypatch.setenv("DATASET_DATABASE_URL", dsn)
        engine = create_engine(dsn.replace("postgresql://", "postgresql+psycopg://", 1))
        migration = importlib.import_module("migrations.versions.0006_dataset_studio")
        with engine.begin() as db, Operations.context(MigrationContext.configure(db)):
            migration.upgrade()
        engine.dispose()
        drive = MemoryDrive()
        monkeypatch.setattr(dataset_api, "DriveStorage", lambda: drive)
        monkeypatch.setattr(dataset_runner, "DriveStorage", lambda: drive)
        monkeypatch.setenv("LANGFUSE_TRACING_ENABLED", "false")
        monkeypatch.setenv("DATASET_STUDIO_TOKEN", "integration-token")
        monkeypatch.setenv("DATASET_OPENAI_API_KEY", "mock-provider")
        rates = tmp_path / "rates.json"
        rates.write_text(json.dumps({
            "as_of": "2026-01-01T00:00:00+00:00", "currency": "USD",
            "models": {"gpt-4o-mini": {"input": "0.000001", "output": "0.000002"},
                       "whisper-1": {"second": "0.0001"}},
        }))
        monkeypatch.setenv("DATASET_RATES_FILE", str(rates))
        client = TestClient(dataset_api.app, headers={"Authorization": "Bearer integration-token"})
        try:
            yield client, drive, rates
        finally:
            client.close()
            connection.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


def test_publish_guard_and_historical_version(service):
    client, drive, _ = service
    assert client.get("/studio/versions", headers={"Authorization": "Bearer bad"}).status_code == 403
    result = client.post("/studio/datasets", json={
        "name": "Text responses", "category": "Text", "purpose": "response", "consent": False,
    })
    assert result.status_code == 201, result.text
    version_id = result.json()["id"]
    base = f"/studio/versions/{version_id}"
    assert client.post(f"{base}/approve-settings", json={}).status_code == 409
    row = {"conversation_id": "a", "turn_id": "t1", "turn_index": 0, "reference_text": "request", "language": "ja"}
    assert client.post(f"{base}/draft", json={"revision": 0, "rows": [row]}).status_code == 200
    assert client.post(f"{base}/publish", json={"revision": 1}).json()["status"] == "FAIL"
    assert client.post(f"{base}/approve-settings", json={}).status_code == 409
    row["expected_output"] = "expected"
    assert client.post(f"{base}/draft", json={"revision": 1, "rows": [row]}).status_code == 200
    drive.fail = True
    assert client.post(f"{base}/publish", json={"revision": 2}).status_code == 503
    assert client.get(base).json()["state"] == "Draft"
    drive.fail = False
    assert client.post(f"{base}/publish", json={"revision": 2}).json()["status"] == "PASS"
    run = client.post(f"{base}/approve-settings", json={"agent": "fixture"}).json()
    fork = client.post(f"{base}/fork", json={}).json()["id"]
    assert client.post(f"/studio/versions/{fork}/publish", json={"revision": 0}).status_code == 200
    assert client.get(base).json()["state"] == "Archived"
    assert client.get(base).json()["rows"][0]["expected_output"] == "expected"
    assert client.post(f"/studio/runs/{run['id']}/approve-cost",
                       json={"quote_id": run["quote"]["id"], "cap": "0"}).status_code == 409


def test_approvals_budget_and_conversation_history(service, monkeypatch):
    client, _, rates = service
    version_id = client.post("/studio/datasets", json={
        "name": "Voice", "category": "Voice", "purpose": "dialogue", "consent": True,
    }).json()["id"]
    base = f"/studio/versions/{version_id}"
    wav = silent_wav()
    aid = client.post(f"{base}/audio", files={"audio": ("a.wav", wav, "audio/wav")}).json()["audio_id"]
    rows = [
        {"conversation_id": convo, "turn_index": index, "turn_id": f"{convo}-{index}", "audio_id": aid,
         "reference_text": f"期待 {convo}", "language": "ja"}
        for convo in ("a", "b") for index in (1, 0)
    ]
    assert client.post(f"{base}/draft", json={"revision": 0, "rows": rows}).status_code == 200
    assert client.post(f"{base}/publish", json={"revision": 1}).json()["status"] == "PASS"
    assert client.get(f"{base}/audio/{aid}").content == wav

    calls = []

    def handle(request):
        if request.url.path.endswith("/transcriptions"):
            assert wav in request.content
            return httpx.Response(200, json={"duration": 0.1, "text": "実際の発話"})
        messages = json.loads(request.content)["messages"]
        calls.append(messages)
        assert messages[-1]["content"] == "実際の発話"
        return httpx.Response(200, json={
            "choices": [{"message": {"content": "実際の応答"}}],
            "usage": {"prompt_tokens": 20, "completion_tokens": 4},
        })

    monkeypatch.setattr(dataset_runner, "model_client", lambda: httpx.Client(
        base_url="https://provider.invalid/v1/", transport=httpx.MockTransport(handle),
    ))

    def quote():
        return client.post(f"{base}/approve-settings", json={}).json()

    def approve(run, cap):
        return client.post(f"/studio/runs/{run['id']}/approve-cost", json={"quote_id": run["quote"]["id"], "cap": cap})

    old = quote()
    dataset_runner.work_one()
    assert not calls and client.get(f"/studio/runs/{old['id']}").json()["state"] == "Quoted"
    run = quote()
    assert approve(old, "1").status_code == 409
    original = rates.read_text()
    rates.write_text(original.replace("0.0001", "0.0002"))
    assert approve(run, "1").status_code == 409
    rates.write_text(original)
    assert approve(run, "1").status_code == 200
    assert approve(run, "1").status_code == 200
    dataset_runner.work_one()
    saved = client.get(f"/studio/runs/{run['id']}").json()
    assert saved["state"] == "Completed", saved
    assert len(calls) == 4
    assert sorted(map(len, calls)) == [2, 2, 4, 4]
    assert all(messages[2]["content"] == "実際の応答" for messages in calls if len(messages) == 4)
    assert len([result for result in saved["results"] if result.get("metrics")]) == 2
    assert float(saved["actual"]) > 0
    budget = quote()
    assert approve(budget, "0").status_code == 200
    dataset_runner.work_one()
    stopped = client.get(f"/studio/runs/{budget['id']}").json()
    assert stopped["state"] == "Stopped" and stopped["reason"] == "budget"
    assert stopped["usage"] == []
    assert len(calls) == 4


def test_build_export_payload_and_write(monkeypatch, tmp_path):
    from decimal import Decimal
    from datetime import datetime, timezone

    run_id = uuid4()
    version_id = uuid4()
    dataset_id = uuid4()
    fake_run = {
        "id": run_id,
        "version_id": version_id,
        "state": "Completed",
        "reason": None,
        "trace_id": "abc123",
        "cap": Decimal("1.50000000"),
        "first_approved_at": datetime(2026, 12, 12, 13, 0, 0, tzinfo=timezone.utc),
        "second_approved_at": datetime(2026, 12, 12, 13, 1, 0, tzinfo=timezone.utc),
        "config": {
            "agent": "care-support",
            "model": "openai/gpt-4o-mini",
            "evaluator": "deterministic",
            "tts": True,
            "tts_model": "hexgrad/kokoro-82m",
            "system_prompt": "SECRET_SYSTEM_PROMPT",
        },
        "quote": {"currency": "USD", "ready": True, "low": "0.01", "high": "0.20"},
        "results": [
            {
                "conversation_id": "conv-02",
                "turn_id": "t2",
                "turn_index": 0,
                "recognized_text": "こんにちは",
                "response": "こんにちは！",
                "tool_calls": [],
                "expected_response_match": True,
                "expected_tools_match": None,
                "judge_pass": None,
            },
            {
                "conversation_id": "conv-01",
                "turn_id": "t1",
                "turn_index": 0,
                "recognized_text": "予約を確認して",
                "response": "確認します。",
                "tool_calls": ["lookup_facility"],
                "expected_response_match": False,
                "expected_tools_match": True,
                "judge_pass": None,
            },
            {
                "conversation_id": "conv-01",
                "metrics": [{"metric": "stt.cer.micro", "raw_value": 0.02}],
            },
        ],
    }
    fake_version = {
        "id": version_id,
        "dataset_id": dataset_id,
        "name": "general-voice-eval-30",
        "number": 1,
        "category": "Voice",
        "purpose": "dialogue",
        "language": "ja",
        "validation": {"status": "PASS", "turns": 2},
    }
    fake_usage = [
        {"component": "STT", "model": "openai/whisper-1", "actual": Decimal("0.0012"), "unconfirmed": None, "unconfirmed_calls": 0},
        {"component": "Agent LLM", "model": "openai/gpt-4o-mini", "actual": Decimal("0.0005"), "unconfirmed": None, "unconfirmed_calls": 0},
    ]

    class FakeResult:
        def __init__(self, row=None, rows=None):
            self._row = row
            self._rows = rows

        def fetchone(self):
            return self._row

        def fetchall(self):
            return self._rows

    class FakeDB:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def execute(self, query, params=None):
            if "FROM studio_run" in query:
                return FakeResult(row=fake_run)
            if "FROM studio_charge" in query:
                return FakeResult(rows=fake_usage)
            raise AssertionError(f"Unexpected query: {query}")

    monkeypatch.setenv("DATASET_EXPORT_DIR", str(tmp_path / "dataset_evals"))
    monkeypatch.setattr(dataset_runner, "connect", lambda: FakeDB())

    out_path = dataset_runner.export_run_result(run_id, fake_version)
    assert out_path is not None and out_path.exists()
    assert out_path.parent == tmp_path / "dataset_evals"
    assert f"general-voice-eval-30_v1_{run_id}.json" in out_path.name

    exported = json.loads(out_path.read_text(encoding="utf-8"))
    assert exported["state"] == "Completed"
    assert "system_prompt" not in exported["config"]
    assert exported["cost"]["actual"] == "0.0017"
    assert exported["summary"]["completed_turns"] == 2
    assert exported["summary"]["expected_response_pass"] == 1
    assert exported["summary"]["expected_response_total"] == 2
    assert exported["summary"]["expected_tools_pass"] == 1
    assert exported["summary"]["avg_cer"] == 0.02
    assert [t["conversation_id"] for t in exported["turn_results"]] == ["conv-01", "conv-02"]


def test_folder_relative_audio_paths_and_hf_helpers():
    from evaluations.dataset_hf import normalize_repo_id
    from evaluations.dataset_storage import is_hf_version

    assert normalize_repo_id("https://huggingface.co/datasets/owner/my-ds/tree/main") == "owner/my-ds"
    assert normalize_repo_id("owner/my-ds") == "owner/my-ds"
    with pytest.raises(ValueError):
        normalize_repo_id("invalid repo id !!")

    assert is_hf_version({"files": {"storage": "huggingface", "repo_id": "owner/my-ds"}}) is True
    assert is_hf_version({"files": {"parquet": "drive-id"}}) is False
    assert is_hf_version({"files": None}) is False

    aid, _ = convert_audio(silent_wav())
    rows = [{"session_id": "c1", "turn": 0, "transcript": "テスト", "audio_path": r".\audio\sample.wav"}]
    mapped = import_rows(
        rows,
        suggest_mapping(list(rows[0])),
        "ja",
        {"audio/sample.wav": aid},
        lambda data: convert_audio(data)[0],
    )
    assert mapped[0]["audio_id"] == aid
