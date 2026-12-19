"""ローカル評価サイト用の Dataset Studio API。"""

import asyncio
from contextlib import asynccontextmanager, suppress
from decimal import Decimal
import hmac
import json
import logging
import os
from pathlib import Path
from typing import Annotated, Any, Literal
from uuid import UUID, uuid4

from dotenv import load_dotenv
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field
import psycopg
from psycopg.types.json import Jsonb
from google.auth.exceptions import GoogleAuthError
from googleapiclient.errors import HttpError

from evaluations.dataset_hf import fetch_hf_audio_bytes, fetch_hf_rows, get_dataset_info, search_datasets
from evaluations.dataset_schema import (
    ALIASES, MAX_AUDIO, MAX_ROWS, MAX_UPLOAD, convert_audio, import_rows, json_bytes, read_input, suggest_mapping, validate,
)
from evaluations.dataset_storage import (
    BASE_DIR, VERSION_SQL, DriveStorage, cache_audio, connect, get_audio, get_version, is_hf_version, load_published, publish,
)
from evaluations.dataset_runner import Settings, has_provider_key, quote, quote_matches, snapshot, work_one

load_dotenv(BASE_DIR / ".env", override=False)
log = logging.getLogger("dataset-studio")


@asynccontextmanager
async def lifespan(_app):
    async def dispatch():
        while True:
            try:
                await asyncio.to_thread(work_one)
            except Exception as exc:
                log.warning("Dataset worker unavailable (%s)", type(exc).__name__)
                await asyncio.sleep(8)
            await asyncio.sleep(1)
    worker = asyncio.create_task(dispatch())
    try:
        yield
    finally:
        worker.cancel()
        with suppress(asyncio.CancelledError):
            await worker


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


@app.middleware("http")
async def protect(request, call_next):
    token = os.getenv("DATASET_STUDIO_TOKEN", "")
    candidate = request.headers.get("authorization", "")
    if not token:
        return JSONResponse({"detail": "Dataset Studioのサーバートークンを設定してください。"}, 503)
    if not hmac.compare_digest(candidate.encode(), f"Bearer {token}".encode()):
        return JSONResponse({"detail": "アクセスが許可されていません。"}, 403)
    if request.method == "POST":
        length = request.headers.get("content-length", "")
        if not length.isdigit() or len(length) > 10 or int(length) > MAX_UPLOAD:
            return JSONResponse({"detail": "リクエストは32 MiB以下にしてください。"}, 413)
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    return response


@app.exception_handler(ValueError)
def invalid(_request, exc):
    # 変換エラーは固定メッセージ。入力された行全体や認証情報はログに残さない。
    return JSONResponse({"detail": str(exc)}, 422)


@app.exception_handler(KeyError)
def missing(_request, _exc):
    return JSONResponse({"detail": "Dataset、Version、またはファイルが見つかりません。"}, 404)


@app.exception_handler(psycopg.Error)
@app.exception_handler(HttpError)
@app.exception_handler(GoogleAuthError)
@app.exception_handler(OSError)
@app.exception_handler(RuntimeError)
def unavailable(_request, exc):
    log.warning("Dataset storage unavailable (%s)", type(exc).__name__)
    return JSONResponse({"detail": "保存先を利用できません。PostgreSQL・Drive認証の設定を確認してください。"}, 503)


class DatasetInput(BaseModel):
    model_config = {"str_strip_whitespace": True, "extra": "forbid"}
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=3000)
    category: Literal["Voice", "Text"]
    purpose: Literal["stt", "response", "task", "dialogue"]
    language: str = Field(default="ja", min_length=1, max_length=40)
    consent: bool


class Draft(BaseModel):
    revision: int = Field(ge=0, strict=True)
    rows: list[dict[str, Any]] = Field(max_length=MAX_ROWS)


class Revision(BaseModel):
    revision: int = Field(ge=0, strict=True)


class Approval(BaseModel):
    quote_id: UUID
    cap: Decimal = Field(ge=0, le=10000, max_digits=12, decimal_places=8)


class HfInspectInput(BaseModel):
    model_config = {"extra": "forbid"}
    repo_id: str = Field(min_length=1, max_length=200)
    config: str | None = Field(default=None, max_length=120)
    split: str = Field(default="train", min_length=1, max_length=80)
    max_rows: int = Field(default=50, ge=1, le=MAX_ROWS)


class HfImportInput(BaseModel):
    model_config = {"extra": "forbid"}
    repo_id: str = Field(min_length=1, max_length=200)
    config: str | None = Field(default=None, max_length=120)
    split: str = Field(default="train", min_length=1, max_length=80)
    max_rows: int = Field(default=50, ge=1, le=MAX_ROWS)
    revision: str | None = Field(default=None, max_length=120)
    mapping: dict[str, str]
    version_revision: int = Field(ge=0, strict=True)


def _storage_for(version):
    return None if is_hf_version(version) else DriveStorage()


def public_version(version):
    public = {key: value for key, value in version.items() if key not in ("rows", "files", "consent")}
    files = version.get("files") if isinstance(version.get("files"), dict) else {}
    if files.get("storage") == "huggingface":
        public["storage"] = "huggingface"
        public["hf_reference"] = {
            "repo_id": files.get("repo_id"),
            "config": files.get("config"),
            "split": files.get("split"),
            "revision": files.get("revision"),
            "max_rows": files.get("max_rows"),
        }
    else:
        public["storage"] = "google_drive"
        public["hf_reference"] = None
    rows, checked = version.get("rows"), version["validation"]
    public["summary"] = {
        "status": checked["status"] if checked else "Unchecked",
        "turns": checked["turns"] if checked else len(rows or []),
        "conversations": checked["conversations"] if checked else len({
            row["conversation_id"] for row in rows or [] if isinstance(row.get("conversation_id"), str)
        }),
        "duration_ms": checked["duration_ms"] if checked else 0,
        "complete": checked["complete"] if checked else None,
    }
    return public


def assert_draft(version, revision=None):
    if version["state"] != "Draft":
        raise HTTPException(409, "編集できるのはDraftのみです。")
    if revision is not None and version["revision"] != revision:
        raise HTTPException(409, "Draftが更新されています。再読み込みしてください。")


def assert_published(version):
    if version["state"] != "Published" or (version["validation"] or {}).get("status") != "PASS":
        raise HTTPException(409, "評価には検証PASSの公開版が必要です。")


def upload_bytes(upload, limit):
    data = upload.file.read(limit + 1)
    if len(data) > limit:
        raise ValueError("ファイルがアップロード上限を超えています。")
    return data


@app.get("/studio/versions")
def versions():
    with connect() as db:
        rows = db.execute(VERSION_SQL.replace("SELECT v.*,", """SELECT v.*,
            (SELECT count(*) FROM studio_run r WHERE v.id=r.version_id AND second_approved_at IS NOT NULL) AS run_count,""")
            + " ORDER BY v.created_at DESC").fetchall()
    return [public_version(row) for row in rows]


@app.post("/studio/datasets", status_code=201)
def create_dataset(payload: DatasetInput):
    if payload.category == "Voice" and not payload.consent:
        raise ValueError("合成データまたは同意済みのテスト音声であることを確認してください。")
    if payload.purpose == "stt" and payload.category != "Voice":
        raise ValueError("STT評価にはVoiceを選択してください。")
    dataset_id, version_id = uuid4(), uuid4()
    with connect() as db:
        db.execute("""INSERT INTO studio_dataset(id,name,description,category,purpose,language,consent)
                      VALUES (%s,%s,%s,%s,%s,%s,%s)""",
                   (dataset_id, payload.name, payload.description, payload.category, payload.purpose,
                    payload.language, payload.consent))
        db.execute("""INSERT INTO studio_version(id,dataset_id,number,state,source,rows)
                      VALUES (%s,%s,1,'Draft','Builder','[]')""", (version_id, dataset_id))
    return {"id": version_id}


@app.get("/studio/versions/{version_id}")
def detail(version_id: UUID):
    with connect() as db:
        version = get_version(db, version_id)
        history = db.execute("""SELECT id, number, state FROM studio_version WHERE dataset_id=%s
                                ORDER BY number DESC""", (version["dataset_id"],)).fetchall()
        runs = db.execute("""SELECT id, state FROM studio_run WHERE version_id=%s
                             AND second_approved_at IS NOT NULL ORDER BY second_approved_at DESC""",
                          (version_id,)).fetchall()
    rows = version["rows"] if version["state"] == "Draft" else load_published(version, _storage_for(version))[0]
    return {**public_version(version), "rows": rows, "history": history, "runs": runs}


@app.post("/studio/versions/{version_id}/fork", status_code=201)
def fork_version(version_id: UUID):
    with connect() as db:
        version = get_version(db, version_id, lock=True)
        if version["state"] == "Draft":
            return {"id": version_id}
        latest = db.execute("SELECT id, number, state FROM studio_version WHERE dataset_id=%s ORDER BY number DESC LIMIT 1",
                            (version["dataset_id"],)).fetchone()
        if latest["state"] == "Draft":
            raise HTTPException(409, "既存のDraftを編集してください。")
        rows, _ = load_published(version, _storage_for(version))
        new_id = uuid4()
        db.execute("""INSERT INTO studio_version(id,dataset_id,number,state,source,rows)
                      VALUES (%s,%s,%s,'Draft','Builder',%s)""",
                   (new_id, version["dataset_id"], latest["number"] + 1, Jsonb(rows)))
        return {"id": new_id}


@app.post("/studio/versions/{version_id}/draft")
def save_draft(version_id: UUID, payload: Draft):
    with connect() as db:
        version = get_version(db, version_id, lock=True)
        assert_draft(version, payload.revision)
        db.execute("""UPDATE studio_version SET rows=%s, revision=revision+1, validation=NULL WHERE id=%s""",
                   (Jsonb(payload.rows, dumps=lambda value: json_bytes(value).decode()), version_id))
        return {"revision": version["revision"] + 1}


@app.post("/studio/versions/{version_id}/validate")
def validate_draft(version_id: UUID, payload: Revision):
    with connect() as db:
        version = get_version(db, version_id, lock=True)
        assert_draft(version, payload.revision)
        summary, _ = validate(version["rows"], version["category"], version["purpose"],
                              lambda aid: get_audio(db, version["dataset_id"], aid))
        db.execute("UPDATE studio_version SET validation=%s WHERE id=%s", (Jsonb(summary), version_id))
    return summary


@app.post("/studio/versions/{version_id}/publish")
def publish_version(version_id: UUID, payload: Revision):
    with connect() as db:
        version = get_version(db, version_id, lock=True)
        if version["state"] == "Published" and version["revision"] == payload.revision:
            return version["validation"]
        assert_draft(version, payload.revision)
        return publish(db, version, _storage_for(version))


@app.post("/studio/versions/{version_id}/audio")
def upload_audio(version_id: UUID, audio: Annotated[UploadFile, File()]):
    aid, wav = convert_audio(upload_bytes(audio, MAX_AUDIO))
    with connect() as db:
        version = get_version(db, version_id, lock=True)
        assert_draft(version)
        if not version["consent"]:
            raise HTTPException(409, "音声を追加できるのは同意済みのDraftです。")
        cache_audio(db, version["dataset_id"], aid, wav)
    return {"audio_id": aid}


@app.get("/studio/versions/{version_id}/audio/{aid}")
def play_audio(version_id: UUID, aid: str):
    with connect() as db:
        version = get_version(db, version_id)
        if version["state"] == "Draft":
            data = get_audio(db, version["dataset_id"], aid)
        elif is_hf_version(version):
            _, audio_map = load_published(version, None, with_audio=True)
            if aid not in audio_map:
                raise KeyError(aid)
            data = audio_map[aid]
        else:
            data = DriveStorage().get(version["files"]["audio"][aid])
    return Response(data, media_type="audio/wav")


@app.post("/studio/import/inspect")
def inspect_import(dataset: Annotated[UploadFile, File()]):
    rows = read_input(dataset.filename or "", upload_bytes(dataset, MAX_UPLOAD))
    columns = list(dict.fromkeys(column for row in rows for column in row))
    if len(columns) > 100:
        raise ValueError("列は100個まで指定できます。")

    def preview(value):
        if isinstance(value, bytes):
            return f"音声バイナリ ({len(value)} bytes)"
        if isinstance(value, dict):
            return "[構造化データ]"
        return str(value)[:300] if value is not None else ""
    return {"columns": columns, "mapping": suggest_mapping(columns), "count": len(rows),
            "preview": [{column: preview(row.get(column)) for column in columns} for row in rows[:5]]}


@app.post("/studio/versions/{version_id}/import")
def apply_import(version_id: UUID, dataset: Annotated[UploadFile, File()], mapping: Annotated[str, Form()],
                 revision: Annotated[int, Form()], audio: Annotated[list[UploadFile] | None, File()] = None,
                 audio_paths: Annotated[str | None, Form()] = None):
    raw = read_input(dataset.filename or "", upload_bytes(dataset, MAX_UPLOAD))
    selected = json.loads(mapping)
    columns = {column for row in raw for column in row}
    if not isinstance(selected, dict) or any(
        key not in ALIASES or not isinstance(value, str) or value and value not in columns
        for key, value in selected.items()
    ):
        raise ValueError("カラム割り当てを確認してください。")
    rel_paths: list[str] = []
    if audio_paths:
        parsed_paths = json.loads(audio_paths)
        if isinstance(parsed_paths, list):
            rel_paths = [str(p).replace("\\", "/").lstrip("./") for p in parsed_paths]
    with connect() as db:
        version = get_version(db, version_id, lock=True)
        assert_draft(version, revision)

        def add_audio(data):
            if not version["consent"]:
                raise ValueError("音声取り込みには合成データまたは同意済みのテスト音声を指定してください。")
            aid, wav = convert_audio(data)
            cache_audio(db, version["dataset_id"], aid, wav)
            return aid

        uploaded: dict[str, str] = {}
        for idx, item in enumerate(audio or []):
            rel = rel_paths[idx] if idx < len(rel_paths) and rel_paths[idx] else (item.filename or "")
            rel = rel.replace("\\", "/").lstrip("./")
            if not rel or rel in uploaded:
                raise ValueError("音声ファイル名は空欄または重複にできません。")
            aid = add_audio(upload_bytes(item, MAX_AUDIO))
            uploaded[rel] = aid
            basename = Path(rel).name
            if basename and basename not in uploaded:
                uploaded[basename] = aid
        rows = import_rows(raw, selected, version["language"], uploaded, add_audio)
        summary, _ = validate(rows, version["category"], version["purpose"],
                              lambda aid: get_audio(db, version["dataset_id"], aid))
        db.execute("""UPDATE studio_version SET rows=%s, validation=%s, revision=revision+1, source='Importer', files=NULL
                      WHERE id=%s""", (Jsonb(rows), Jsonb(summary), version_id))
    return {"revision": version["revision"] + 1, "rows": rows, "validation": summary, "storage": "google_drive"}


@app.get("/studio/import/huggingface/search")
def hf_search(q: str = "", modality: str = "all", language: str = "", sort: str = "downloads",
              public_only: bool = False, limit: int = 20):
    return {"items": search_datasets(q, modality=modality, language=language, sort=sort,
                                     public_only=public_only, limit=limit)}


@app.get("/studio/import/huggingface/info")
def hf_info(repo_id: str):
    return get_dataset_info(repo_id)


@app.post("/studio/import/huggingface/inspect")
def hf_inspect(payload: HfInspectInput):
    fetched = fetch_hf_rows(payload.repo_id, config=payload.config, split=payload.split, max_rows=payload.max_rows)
    rows = fetched["rows"]
    columns = list(dict.fromkeys(column for row in rows for column in row))
    if len(columns) > 100:
        raise ValueError("列は100個まで指定できます。")

    def preview(value):
        if isinstance(value, bytes):
            return f"音声バイナリ ({len(value)} bytes)"
        if isinstance(value, dict):
            if "bytes" in value and isinstance(value.get("bytes"), bytes):
                return f"音声バイナリ ({len(value['bytes'])} bytes)"
            return "[構造化データ]"
        return str(value)[:300] if value is not None else ""

    return {
        "columns": columns,
        "mapping": suggest_mapping(columns),
        "count": len(rows),
        "preview": [{column: preview(row.get(column)) for column in columns} for row in rows[:5]],
        "repo_id": fetched["repo_id"],
        "revision": fetched["revision"],
        "config": fetched["config"],
        "split": fetched["split"],
        "max_rows": fetched["max_rows"],
    }


@app.post("/studio/versions/{version_id}/import/huggingface")
def hf_apply_import(version_id: UUID, payload: HfImportInput):
    fetched = fetch_hf_rows(
        payload.repo_id,
        config=payload.config,
        split=payload.split,
        max_rows=payload.max_rows,
        revision=payload.revision,
    )
    raw = fetched["rows"]
    selected = payload.mapping
    columns = {column for row in raw for column in row}
    if not isinstance(selected, dict) or any(
        key not in ALIASES or not isinstance(value, str) or value and value not in columns
        for key, value in selected.items()
    ):
        raise ValueError("カラム割り当てを確認してください。")

    with connect() as db:
        version = get_version(db, version_id, lock=True)
        assert_draft(version, payload.version_revision)

        def add_audio(data: bytes):
            if not version["consent"]:
                raise ValueError("音声取り込みには合成データまたは同意済みのテスト音声を指定してください。")
            aid, wav = convert_audio(data)
            cache_audio(db, version["dataset_id"], aid, wav)
            return aid

        uploaded: dict[str, str] = {}
        audio_col = selected.get("audio")
        if audio_col:
            for row in raw:
                ref = row.get(audio_col)
                path_ref = None
                if isinstance(ref, dict) and not ref.get("bytes") and isinstance(ref.get("path"), str):
                    path_ref = ref["path"]
                elif isinstance(ref, str) and ref:
                    path_ref = ref
                if path_ref and path_ref not in uploaded:
                    audio_bytes = fetch_hf_audio_bytes(fetched["repo_id"], fetched["revision"], path_ref)
                    if audio_bytes:
                        uploaded[path_ref] = add_audio(audio_bytes)

        rows = import_rows(raw, selected, version["language"], uploaded, add_audio)
        summary, _ = validate(rows, version["category"], version["purpose"],
                              lambda aid: get_audio(db, version["dataset_id"], aid))
        hf_files = {
            "storage": "huggingface",
            "repo_id": fetched["repo_id"],
            "revision": fetched["revision"],
            "config": fetched["config"],
            "split": fetched["split"],
            "max_rows": fetched["max_rows"],
            "mapping": selected,
        }
        db.execute(
            """UPDATE studio_version SET rows=%s, validation=%s, revision=revision+1, source='HuggingFace', files=%s
               WHERE id=%s""",
            (Jsonb(rows), Jsonb(summary), Jsonb(hf_files), version_id),
        )
    return {
        "revision": version["revision"] + 1,
        "rows": rows,
        "validation": summary,
        "storage": "huggingface",
        "hf_reference": {k: hf_files[k] for k in ("repo_id", "config", "split", "revision", "max_rows")},
    }


@app.get("/studio/versions/{version_id}/execution")
def execution_source(version_id: UUID):
    with connect() as db:
        return public_version(get_version(db, version_id))


@app.post("/studio/versions/{version_id}/approve-settings", status_code=201)
def approve_settings(version_id: UUID, settings: Settings):
    with connect() as db:
        version = get_version(db, version_id, lock=True)
        assert_published(version)
        rows, _ = load_published(version, _storage_for(version))
        config = snapshot(settings, version)
        estimate = quote(config, rows)
        run_id = uuid4()
        db.execute("UPDATE studio_run SET state='Superseded' WHERE version_id=%s AND state='Quoted'", (version_id,))
        db.execute("""INSERT INTO studio_run(id,version_id,config,quote,state) VALUES (%s,%s,%s,%s,'Quoted')""",
                   (run_id, version_id, Jsonb(config), Jsonb(estimate)))
    return {"id": run_id, "quote": estimate}


def get_run(db, run_id, *, lock=False):
    row = db.execute("SELECT * FROM studio_run WHERE id=%s" + (" FOR UPDATE" if lock else ""), (run_id,)).fetchone()
    if not row:
        raise KeyError("Run")
    return row


@app.post("/studio/runs/{run_id}/approve-cost")
def approve_cost(run_id: UUID, approval: Approval):
    with connect() as db:
        initial = get_run(db, run_id)
        version = get_version(db, initial["version_id"], lock=True)
        run = get_run(db, run_id, lock=True)
        estimate = run["quote"]
        if str(approval.quote_id) != estimate["id"]:
            raise HTTPException(409, "見積もりIDが一致しません。")
        if run["second_approved_at"]:
            if run["cap"] != approval.cap:
                raise HTTPException(409, "承認済みの上限は変更できません。")
            return {"id": run_id, "state": run["state"]}
        if run["state"] != "Quoted":
            raise HTTPException(409, "設定を再承認してください。")
        assert_published(version)
        if not estimate["ready"] or (estimate["items"] and not has_provider_key()):
            raise HTTPException(409, "All unit rates and OPENROUTER_API_KEY (or DATASET_OPENAI_API_KEY) must be configured.")
        rows, _ = load_published(version, _storage_for(version), with_audio=True)
        if not quote_matches(estimate, quote(run["config"], rows)):
            raise HTTPException(409, "料金前提が更新されました。再見積もり・承認してください。")
        db.execute("UPDATE studio_run SET state='Queued', cap=%s, second_approved_at=now() WHERE id=%s",
                   (approval.cap, run_id))
        return {"id": run_id, "state": "Queued"}


@app.post("/studio/runs/{run_id}/revoke")
def revoke(run_id: UUID):
    with connect() as db:
        run = get_run(db, run_id, lock=True)
        if run["state"] not in ("Quoted", "Superseded"):
            raise HTTPException(409, "承認はすでに確定しています。")
        db.execute("UPDATE studio_run SET state='Superseded' WHERE id=%s", (run_id,))
    return {"id": run_id}


@app.post("/studio/runs/{run_id}/stop")
def stop(run_id: UUID):
    with connect() as db:
        get_run(db, run_id, lock=True)
        db.execute("""UPDATE studio_run SET stop_requested=true, reason=COALESCE(reason,'user'),
                      state=CASE WHEN state='Queued' THEN 'Stopped' ELSE state END
                      WHERE id=%s AND state IN ('Queued','Running')""", (run_id,))
    return {"id": run_id}


@app.get("/studio/runs/{run_id}")
def run_detail(run_id: UUID):
    with connect() as db:
        run = get_run(db, run_id)
        usage = db.execute("""SELECT component, model, sum(actual) AS actual,
                              sum(reserved) FILTER (WHERE actual IS NULL) AS unconfirmed,
                              count(*) FILTER (WHERE actual IS NULL) AS unconfirmed_calls
                              FROM studio_charge WHERE run_id=%s GROUP BY component, model""", (run_id,)).fetchall()
    run["config"].pop("system_prompt", None)
    total = sum((row["actual"] or Decimal(0) for row in usage), Decimal(0))
    run["actual"] = str(total)
    run["cap"] = str(run["cap"]) if run["cap"] is not None else None
    run["difference"] = (str(total - Decimal(run["quote"]["high"]))
                         if run["state"] in ("Completed", "Stopped", "Failed") and run["quote"]["ready"]
                         and not any(row["unconfirmed_calls"] for row in usage) else None)
    run["usage"] = usage
    return run


@app.get("/studio/runs")
def runs():
    with connect() as db:
        return db.execute("""
            SELECT r.id, r.version_id, r.state, r.trace_id, r.second_approved_at, d.name, v.number,
                   r.quote->>'high' AS estimate,
                   COALESCE(sum(c.actual),0) AS actual,
                   count(c.id) FILTER (WHERE c.actual IS NULL) AS unconfirmed_calls
            FROM studio_run r JOIN studio_version v ON v.id=r.version_id
            JOIN studio_dataset d ON d.id=v.dataset_id LEFT JOIN studio_charge c ON c.run_id=r.id
            WHERE r.second_approved_at IS NOT NULL GROUP BY r.id,d.name,v.number
            ORDER BY r.second_approved_at DESC LIMIT 100
        """).fetchall()


@app.get("/v1/configs/{agent_id}")
def get_sdk_config(agent_id: str, version: str | None = None):
    """Serve versioned, non-secret Conversation Controller SDK configuration."""
    from controller_config_service import build_sdk_config

    cfg = build_sdk_config(agent_id=agent_id)
    if version is not None and cfg.config_version != version:
        raise HTTPException(
            status_code=404,
            detail=f"Config version {version!r} not found (active={cfg.config_version!r})",
        )
    return cfg.model_dump(mode="json")


@app.get("/v1/prices")
def get_sdk_prices():
    """Serve versioned fixed-point PriceTable for TokenUsageManager."""
    from controller_config_service import build_price_table

    return build_price_table().model_dump(mode="json")
