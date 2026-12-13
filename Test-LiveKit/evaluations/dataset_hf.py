"""Hugging Face Hub からの Dataset 検索・メタデータ取得・部分読み込み。"""

from __future__ import annotations

import io
import os
import re
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx
import pyarrow as pa
import pyarrow.parquet as pq
from huggingface_hub import HfApi, hf_hub_download

from evaluations.dataset_schema import MAX_AUDIO, MAX_ROWS, MAX_UPLOAD, read_input

DATASETS_SERVER = "https://datasets-server.huggingface.co"
HF_TIMEOUT = 25.0
MAX_HF_PARQUET_BYTES = 128 * 1024 * 1024  # 128 MiB safety guard per parquet shard


def hf_token() -> str | None:
    token = os.getenv("HF_TOKEN", "").strip() or os.getenv("HUGGINGFACE_HUB_TOKEN", "").strip()
    return token or None


def _auth_headers() -> dict[str, str]:
    token = hf_token()
    return {"Authorization": f"Bearer {token}"} if token else {}


def normalize_repo_id(raw: str) -> str:
    value = (raw or "").strip()
    if value.startswith(("http://", "https://")):
        parsed = urlparse(value)
        parts = [p for p in parsed.path.strip("/").split("/") if p]
        if parts and parts[0] == "datasets":
            parts = parts[1:]
        value = "/".join(parts[:2])
    value = value.strip("/")
    if not value or not re.fullmatch(r"[A-Za-z0-9._-]+(?:/[A-Za-z0-9._-]+)?", value):
        raise ValueError("有効な Hugging Face Dataset Repo ID（例: owner/dataset）を指定してください。")
    return value


def search_datasets(
    query: str = "",
    *,
    modality: str = "all",
    language: str = "",
    sort: str = "downloads",
    public_only: bool = False,
    limit: int = 20,
) -> list[dict[str, Any]]:
    limit = max(1, min(int(limit), 30))
    sort_key = sort if sort in ("downloads", "likes", "last_modified") else "downloads"
    filters: list[str] = []
    if modality == "audio":
        filters.append("modality:audio")
    elif modality == "text":
        filters.append("modality:text")
    if language in ("ja", "en"):
        filters.append(f"language:{language}")

    api = HfApi(token=hf_token())
    # Fetch slightly more if filtering gated/private client-side.
    fetch_limit = limit * 2 if public_only else limit
    try:
        items = api.list_datasets(
            search=(query or "").strip() or None,
            filter=filters or None,
            sort=sort_key,
            limit=fetch_limit,
        )
        results: list[dict[str, Any]] = []
        for ds in items:
            gated = bool(getattr(ds, "gated", False))
            private = bool(getattr(ds, "private", False))
            if public_only and (gated or private):
                continue
            tags = list(getattr(ds, "tags", None) or [])
            langs = [t.split(":", 1)[1] for t in tags if t.startswith("language:")][:4]
            tasks = [t.split(":", 1)[1] for t in tags if t.startswith("task_categories:")][:3]
            last_mod = getattr(ds, "last_modified", None)
            results.append(
                {
                    "repo_id": ds.id,
                    "downloads": int(getattr(ds, "downloads", 0) or 0),
                    "likes": int(getattr(ds, "likes", 0) or 0),
                    "last_modified": last_mod.isoformat() if hasattr(last_mod, "isoformat") else (str(last_mod) if last_mod else None),
                    "gated": gated,
                    "private": private,
                    "languages": langs,
                    "tasks": tasks,
                    "tags": [t for t in tags if not t.startswith(("arxiv:", "region:", "size_categories:"))][:6],
                }
            )
            if len(results) >= limit:
                break
        return results
    except Exception as exc:
        raise ValueError(f"Hugging Face 検索に失敗しました: {type(exc).__name__}") from exc


def get_dataset_info(raw_repo_id: str) -> dict[str, Any]:
    repo_id = normalize_repo_id(raw_repo_id)
    api = HfApi(token=hf_token())
    try:
        info = api.dataset_info(repo_id)
    except Exception as exc:
        raise ValueError(f"Hugging Face Dataset '{repo_id}' を取得できません（存在しないか認証が必要です）。") from exc

    gated = bool(getattr(info, "gated", False))
    private = bool(getattr(info, "private", False))
    sha = getattr(info, "sha", None) or "main"

    configs: dict[str, list[str]] = {}
    try:
        resp = httpx.get(
            f"{DATASETS_SERVER}/splits",
            params={"dataset": repo_id},
            headers=_auth_headers(),
            timeout=HF_TIMEOUT,
        )
        if resp.status_code == 200:
            for item in resp.json().get("splits") or []:
                cfg = str(item.get("config") or "default")
                spl = str(item.get("split") or "train")
                configs.setdefault(cfg, [])
                if spl not in configs[cfg]:
                    configs[cfg].append(spl)
    except Exception:
        pass

    if not configs:
        configs = {"default": ["train"]}

    default_config = next(iter(configs))
    default_split = configs[default_config][0] if configs[default_config] else "train"
    return {
        "repo_id": repo_id,
        "revision": sha,
        "gated": gated,
        "private": private,
        "downloads": int(getattr(info, "downloads", 0) or 0),
        "likes": int(getattr(info, "likes", 0) or 0),
        "configs": configs,
        "default_config": default_config,
        "default_split": default_split,
    }


def _read_parquet_head(data: bytes, max_rows: int) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with pq.ParquetFile(
        pa.BufferReader(data),
        thrift_string_size_limit=MAX_HF_PARQUET_BYTES,
        thrift_container_size_limit=200_000,
    ) as parquet:
        for batch in parquet.iter_batches(batch_size=min(max_rows, 100)):
            for row in batch.to_pylist():
                rows.append(row)
                if len(rows) >= max_rows:
                    return rows
    return rows


def _download_bytes(url: str, max_bytes: int) -> bytes:
    sink = io.BytesIO()
    with httpx.stream("GET", url, headers=_auth_headers(), timeout=HF_TIMEOUT, follow_redirects=True) as resp:
        resp.raise_for_status()
        for chunk in resp.iter_bytes():
            if sink.tell() + len(chunk) > max_bytes:
                raise ValueError(f"ファイルサイズが上限（{max_bytes // (1024 * 1024)} MiB）を超えています。")
            sink.write(chunk)
    return sink.getvalue()


def _fetch_via_parquet_api(repo_id: str, config: str | None, split: str, max_rows: int) -> list[dict[str, Any]] | None:
    params: dict[str, str] = {"dataset": repo_id}
    if config:
        params["config"] = config
    if split:
        params["split"] = split
    resp = httpx.get(f"{DATASETS_SERVER}/parquet", params=params, headers=_auth_headers(), timeout=HF_TIMEOUT)
    if resp.status_code != 200:
        return None
    files = resp.json().get("parquet_files") or []
    if not files:
        return None
    rows: list[dict[str, Any]] = []
    for entry in files:
        if len(rows) >= max_rows:
            break
        size = entry.get("size")
        if isinstance(size, int) and size > MAX_HF_PARQUET_BYTES:
            continue
        url = entry.get("url")
        if not url:
            continue
        raw = _download_bytes(url, MAX_HF_PARQUET_BYTES)
        remaining = max_rows - len(rows)
        rows.extend(_read_parquet_head(raw, remaining))
    return rows or None


def _fetch_via_repo_files(repo_id: str, revision: str, split: str, max_rows: int) -> list[dict[str, Any]]:
    api = HfApi(token=hf_token())
    all_files = api.list_repo_files(repo_id, repo_type="dataset", revision=revision)
    supported = [f for f in all_files if Path(f).suffix.lower() in {".parquet", ".jsonl", ".json", ".csv"}]
    if not supported:
        raise ValueError("対応形式（.parquet / .jsonl / .json / .csv）のファイルがリポジトリ内に見つかりません。")
    preferred = [f for f in supported if split and split.lower() in f.lower()] or supported
    target = preferred[0]
    local_path = Path(
        hf_hub_download(repo_id=repo_id, filename=target, repo_type="dataset", revision=revision, token=hf_token())
    )
    raw = local_path.read_bytes()
    if target.lower().endswith(".parquet"):
        return _read_parquet_head(raw, max_rows)
    if len(raw) > MAX_UPLOAD:
        raise ValueError("リポジトリ内のデータファイルが32 MiBを超えています。")
    return read_input(target, raw)[:max_rows]


def fetch_hf_rows(
    raw_repo_id: str,
    *,
    config: str | None = None,
    split: str = "train",
    max_rows: int = 50,
    revision: str | None = None,
) -> dict[str, Any]:
    repo_id = normalize_repo_id(raw_repo_id)
    clamped = max(1, min(int(max_rows), MAX_ROWS))
    info = get_dataset_info(repo_id)
    resolved_revision = revision or info["revision"]
    resolved_config = config or info["default_config"]
    resolved_split = split or info["default_split"]

    rows: list[dict[str, Any]] | None = None
    try:
        rows = _fetch_via_parquet_api(repo_id, resolved_config, resolved_split, clamped)
    except Exception:
        rows = None

    if rows is None:
        rows = _fetch_via_repo_files(repo_id, resolved_revision, resolved_split, clamped)

    if not rows:
        raise ValueError("Hugging Face Dataset から行を読み込めませんでした。")

    return {
        "repo_id": repo_id,
        "revision": resolved_revision,
        "config": resolved_config,
        "split": resolved_split,
        "max_rows": clamped,
        "rows": rows[:clamped],
    }


def fetch_hf_audio_bytes(repo_id: str, revision: str, audio_path: str) -> bytes | None:
    cleaned = (audio_path or "").lstrip("/")
    if not cleaned or ".." in Path(cleaned).parts:
        return None
    try:
        local_path = Path(
            hf_hub_download(repo_id=repo_id, filename=cleaned, repo_type="dataset", revision=revision, token=hf_token())
        )
        data = local_path.read_bytes()
        if 0 < len(data) <= MAX_AUDIO:
            return data
    except Exception:
        return None
    return None
