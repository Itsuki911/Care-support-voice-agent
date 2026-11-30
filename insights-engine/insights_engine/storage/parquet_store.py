"""Bronze / Silver Parquet & projection cache storage for Insights Engine."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import polars as pl

from insights_engine.schemas.topics import NormalizedAssignment


class ParquetStore:
    """Manages Bronze (raw SDK dumps), Silver (normalized Parquet), and UMAP projection cache."""

    def __init__(self, data_dir: Path) -> None:
        self.data_dir = data_dir
        self.bronze_dir = data_dir / "bronze"
        self.silver_dir = data_dir / "silver"
        self.cache_dir = data_dir / "cache" / "projections"
        for d in (self.bronze_dir, self.silver_dir, self.cache_dir):
            d.mkdir(parents=True, exist_ok=True)

    def save_bronze(self, run_id: str, name: str, payload: Any) -> Path:
        run_dir = self.bronze_dir / run_id
        run_dir.mkdir(parents=True, exist_ok=True)
        path = run_dir / f"{name}.json"
        path.write_text(json.dumps(payload, ensure_ascii=False, default=str), encoding="utf-8")
        return path

    def save_silver_assignments(self, run_id: str, assignments: list[NormalizedAssignment]) -> Path | None:
        if not assignments:
            return None
        run_dir = self.silver_dir / run_id
        run_dir.mkdir(parents=True, exist_ok=True)
        rows = [a.model_dump(mode="json") for a in assignments]
        df = pl.DataFrame(rows)
        path = run_dir / "assignments.parquet"
        df.write_parquet(path)
        return path

    def load_silver_assignments(self, run_id: str) -> pl.DataFrame | None:
        path = self.silver_dir / run_id / "assignments.parquet"
        if not path.is_file():
            return None
        return pl.read_parquet(path)

    @staticmethod
    def compute_projection_hash(
        facet: str,
        embedding_provider: str,
        embedding_model: str,
        n_neighbors: int,
        random_seed: int,
        items: list[tuple[str, str]],
    ) -> str:
        hasher = hashlib.sha256()
        meta = f"{facet}|{embedding_provider}|{embedding_model}|{n_neighbors}|{random_seed}"
        hasher.update(meta.encode("utf-8"))
        for trace_id, text in sorted(items, key=lambda x: x[0]):
            hasher.update(b"\n")
            hasher.update(trace_id.encode("utf-8"))
            hasher.update(b":")
            hasher.update(text.encode("utf-8"))
        return hasher.hexdigest()[:24]

    def load_projection_cache(self, input_hash: str) -> dict[str, tuple[float, float]] | None:
        path = self.cache_dir / f"{input_hash}.parquet"
        if not path.is_file():
            return None
        df = pl.read_parquet(path)
        return {str(row["trace_id"]): (float(row["x"]), float(row["y"])) for row in df.iter_rows(named=True)}

    def save_projection_cache(
        self,
        input_hash: str,
        coords: dict[str, tuple[float, float]],
        meta: dict[str, Any],
    ) -> Path:
        rows = [{"trace_id": tid, "x": float(xy[0]), "y": float(xy[1])} for tid, xy in coords.items()]
        df = pl.DataFrame(rows)
        path = self.cache_dir / f"{input_hash}.parquet"
        df.write_parquet(path)
        meta_path = self.cache_dir / f"{input_hash}.meta.json"
        meta_payload = {**meta, "saved_at": datetime.now(timezone.utc).isoformat()}
        meta_path.write_text(json.dumps(meta_payload, ensure_ascii=False), encoding="utf-8")
        return path
