"""Dataset Studio の共通 Turn スキーマと検証。"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import shutil
import subprocess
import wave
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any
from uuid import uuid4

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
from pydantic import BaseModel, Field, ValidationError

MAX_ROWS = 500
MAX_UPLOAD = 32 * 1024 * 1024
MAX_AUDIO = 8 * 1024 * 1024
MAX_SECONDS = 60

ALIASES = {
    "conversation_id": ("conversation", "session_id", "dialogue_id"),
    "turn_index": ("turn", "turn_number"),
    "turn_id": ("utterance_id",),
    "audio": ("audio_path", "audio_file", "wav", "path"),
    "reference_text": ("text", "transcript", "sentence", "utterance"),
    "language": ("lang", "locale"),
    "expected_output": ("expected_response", "answer"),
    "expected_intent": ("intent",),
    "expected_tool_calls": ("tools",),
    "speaker_id": ("speaker",),
    "environment": (),
    "noise_level": (),
    "difficulty": (),
    "tags": (),
    "conversation_expected": (),
}

TEXT_FIELDS = (
    "dataset_id", "version_id", "conversation_id", "turn_id", "audio_id", "audio_path",
    "reference_text", "language", "expected_output", "expected_intent", "speaker_id",
    "environment", "noise_level", "difficulty", "source", "created_at", "conversation_expected",
)
SCHEMA = pa.schema(
    [(name, pa.string()) for name in TEXT_FIELDS]
    + [(name, pa.int32()) for name in
       ("turn_index", "duration_ms", "sample_rate", "channels", "original_sample_rate", "original_channels")]
    + [(name, pa.list_(pa.string())) for name in ("tags", "expected_tool_calls")],
    metadata={b"schema_version": b"1"},
)


class Turn(BaseModel):
    model_config = {"strict": True, "str_strip_whitespace": True}

    conversation_id: str = Field(min_length=1, max_length=160)
    turn_id: str = Field(min_length=1, max_length=160)
    turn_index: int = Field(ge=0, lt=MAX_ROWS)
    reference_text: str = Field(min_length=1, max_length=3000)
    language: str = Field(min_length=1, max_length=40)
    audio_id: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    expected_output: str | None = Field(default=None, max_length=3000)
    expected_intent: str | None = Field(default=None, max_length=160)
    expected_tool_calls: list[str] = Field(default_factory=list, max_length=30)
    tags: list[str] = Field(default_factory=list, max_length=30)
    speaker_id: str | None = Field(default=None, max_length=160)
    environment: str | None = Field(default=None, max_length=160)
    noise_level: str | None = Field(default=None, max_length=160)
    difficulty: str | None = Field(default=None, max_length=160)
    conversation_expected: str | None = Field(default=None, max_length=3000)


def digest(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def json_bytes(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False).encode()


def to_parquet(rows: list[dict]) -> bytes:
    sink = pa.BufferOutputStream()
    pq.write_table(pa.Table.from_pylist(rows, schema=SCHEMA), sink)
    return sink.getvalue().to_pybytes()


def read_input(filename: str, data: bytes) -> list[dict]:
    suffix = Path(filename).suffix.lower()
    if len(data) > MAX_UPLOAD:
        raise ValueError("ファイルは32 MiB以下にしてください。")
    if suffix not in {".json", ".jsonl", ".csv", ".parquet"}:
        raise ValueError("JSON、JSONL、CSV、Parquetに対応しています。")
    try:
        if suffix == ".parquet":
            with pq.ParquetFile(pa.BufferReader(data), thrift_string_size_limit=MAX_UPLOAD,
                                thrift_container_size_limit=100_000) as parquet:
                metadata = parquet.metadata
                if (metadata.num_rows > MAX_ROWS or metadata.num_columns > 100
                        or sum(metadata.row_group(i).total_byte_size for i in range(metadata.num_row_groups)) > MAX_UPLOAD):
                    raise ValueError()
                rows = parquet.read(use_threads=False).to_pylist()
        elif suffix == ".json":
            rows = json.loads(data.decode("utf-8-sig"))
            if isinstance(rows, dict) and set(rows) == {"rows"}:
                rows = rows["rows"]
        elif suffix == ".jsonl":
            rows = [json.loads(line) for line in data.decode("utf-8-sig").splitlines() if line.strip()]
        else:
            reader = csv.DictReader(io.StringIO(data.decode("utf-8-sig")), strict=True)
            if not reader.fieldnames or len(set(reader.fieldnames)) != len(reader.fieldnames):
                raise ValueError()
            rows = list(reader)
    except (ValueError, pa.ArrowException, OSError, csv.Error, RecursionError) as exc:
        raise ValueError("ファイルを解析できません。UTF-8、列構造、展開後のサイズを確認してください。") from exc
    if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_ROWS:
        raise ValueError(f"1〜{MAX_ROWS}行のデータが必要です。")
    if any(not isinstance(row, dict) or len(row) > 100 or None in row for row in rows):
        raise ValueError("1行1Turnの列構造が必要です。CSVでは各行の列数を揃えてください。")
    return rows


def suggest_mapping(columns: list[str]) -> dict[str, str]:
    available = {column.strip().lower(): column for column in columns}
    return {field: next((available[name] for name in (field, *aliases) if name in available), "")
            for field, aliases in ALIASES.items()}


def import_rows(rows, mapping, language, uploaded, convert):
    normalized = []
    for index, row in enumerate(rows, 1):
        turn = {field: row.get(column) for field, column in mapping.items() if column}
        ref = turn.pop("audio", None)
        if isinstance(ref, dict) and set(ref) <= {"bytes", "path"}:
            ref = ref.get("bytes") or ref.get("path")
        if isinstance(ref, bytes) and ref:
            turn["audio_id"] = convert(ref)
        elif isinstance(ref, str) and ref:
            norm_ref = ref.replace("\\", "/").lstrip("./")
            turn["audio_id"] = uploaded.get(ref) or uploaded.get(norm_ref) or uploaded.get(Path(norm_ref).name)
            if not turn["audio_id"]:
                turn["unresolved_audio"] = ref[:200]
        elif ref is not None and ref != "":
            raise ValueError(f"{index}行目の音声の型は処理できません。")
        if not mapping.get("conversation_id"):
            turn["conversation_id"] = str(uuid4())
        if not mapping.get("turn_index"):
            turn["turn_index"] = 0 if not mapping.get("conversation_id") else None
        if not mapping.get("turn_id"):
            turn["turn_id"] = str(uuid4())
        turn["language"] = turn.get("language") or language
        if isinstance(turn.get("turn_index"), str) and turn["turn_index"].isascii() and turn["turn_index"].isdigit() and len(turn["turn_index"]) <= 4:
            turn["turn_index"] = int(turn["turn_index"])
        for field in ("tags", "expected_tool_calls"):
            if isinstance(turn.get(field), str):
                turn[field] = [item.strip() for item in turn[field].split(",") if item.strip()]
            elif turn.get(field) is None:
                turn[field] = []
        try:
            json_bytes(turn)
        except (ValueError, TypeError, RecursionError) as exc:
            raise ValueError(f"{index}行目の型またはネスト構造は処理できません。") from exc
        normalized.append(turn)
    return normalized


def _wav_info(data: bytes) -> dict:
    with wave.open(io.BytesIO(data)) as stream:
        frames, rate = stream.getnframes(), stream.getframerate()
        channels, width = stream.getnchannels(), stream.getsampwidth()
        if not 8000 <= rate <= 192000 or not 1 <= channels <= 8 or not 0 < frames <= MAX_SECONDS * rate:
            raise ValueError("音声は1分以内で、8〜192 kHz、1〜8チャンネルにしてください。")
        samples = stream.readframes(frames)
        if len(samples) != frames * width * channels:
            raise ValueError("WAVが途中で切れています。")
    return {"duration_ms": (frames * 1000 + rate - 1) // rate, "sample_rate": rate,
            "channels": channels, "width": width, "samples": samples}


def convert_audio(data: bytes) -> tuple[str, bytes]:
    if not 0 < len(data) <= MAX_AUDIO:
        raise ValueError("音声は空でない8 MiB以下のファイルにしてください。")
    wav = data.startswith(b"RIFF") and data[8:12] == b"WAVE"
    if wav:
        try:
            if _wav_info(data)["width"] == 2:
                return digest(data), data
        except (EOFError, wave.Error):
            pass
    if wav:
        decoder = "wav"
    elif data.startswith(b"\x1a\x45\xdf\xa3"):
        decoder = "webm"
    elif data.startswith(b"OggS"):
        decoder = "ogg"
    elif data[4:8] == b"ftyp":
        decoder = "mov"
    elif data.startswith(b"ID3") or data[:1] == b"\xff" and data[1:2] >= b"\xe0":
        decoder = "mp3"
    elif data.startswith(b"fLaC"):
        decoder = "flac"
    else:
        raise ValueError("WAV、WebM、Ogg、MP4、MP3、FLAC音声に対応しています。")
    ffmpeg = os.getenv("DATASET_FFMPEG") or shutil.which("ffmpeg")
    if not ffmpeg:
        raise ValueError("録音のWAV変換にはFFmpegが必要です。")
    try:
        decoded = subprocess.run(
            [ffmpeg, "-nostdin", "-v", "error", "-xerror", "-protocol_whitelist", "pipe",
             "-f", decoder, "-i", "pipe:0", "-map", "0:a:0", "-ar", "16000", "-ac", "1",
             "-t", str(MAX_SECONDS + 1), "-f", "s16le", "pipe:1"],
            input=data, capture_output=True, check=True, timeout=20,
        ).stdout
    except (OSError, subprocess.SubprocessError) as exc:
        raise ValueError("音声をデコードできません。") from exc
    if not 0 < len(decoded) <= MAX_SECONDS * 32000 or len(decoded) % 2:
        raise ValueError("音声は1分以内にしてください。")
    output = io.BytesIO()
    with wave.open(output, "wb") as stream:
        stream.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        stream.writeframes(decoded)
    result = output.getvalue()
    return digest(result), result


def validate(rows, category, purpose, audio):
    issues = []
    validated = []
    order = defaultdict(list)
    ids, texts, sounds, failed = set(), set(), set(), set()
    audio_info = {}

    def issue(severity, row, message):
        issues.append({"severity": severity, "row": row, "message": message})
        if severity == "FAIL" and row is not None:
            failed.add(row)

    if not rows:
        issue("FAIL", None, "Turnを追加してください。")
    for index, row in enumerate(rows, 1):
        try:
            turn = Turn.model_validate(row).model_dump()
            if any(not item.strip() or len(item) > 160 for field in ("tags", "expected_tool_calls") for item in turn[field]):
                issue("FAIL", index, "タグとツール名は1〜160文字にしてください。")
        except ValidationError as exc:
            fields = ", ".join(str(error["loc"][0]) for error in exc.errors())
            issue("FAIL", index, f"必須項目または型を確認してください ({fields})。")
            continue
        order[turn["conversation_id"]].append((turn["turn_index"], index))
        if turn["turn_id"] in ids:
            issue("FAIL", index, "Turn IDが重複しています。")
        ids.add(turn["turn_id"])
        if purpose == "response" and not turn["expected_output"]:
            issue("FAIL", index, "期待応答を入力してください。")
        if purpose == "task" and not turn["expected_tool_calls"]:
            issue("FAIL", index, "期待するツール名を入力してください。")
        audio_id = turn["audio_id"]
        if row.get("unresolved_audio") and not audio_id:
            issue("FAIL", index, f"音声参照を解決できません ({row['unresolved_audio']})。")
        if category == "Voice" and not audio_id:
            issue("FAIL", index, "音声が必要です。")
        if audio_id:
            try:
                if audio_id not in audio_info:
                    data = audio(audio_id)
                    if digest(data) != audio_id:
                        raise ValueError()
                    info = _wav_info(data)
                    if info.pop("width") != 2:
                        raise ValueError()
                    samples = np.frombuffer(info.pop("samples"), dtype="<i2").astype(np.float32)
                    warnings = []
                    if np.max(np.abs(samples)) < 32:
                        warnings.append("無音に近い音声です。")
                    if np.mean(np.abs(samples) >= 32760) >= 0.01:
                        warnings.append("音割れの可能性があります。")
                    if len(samples) > 1 and np.mean(np.abs(np.diff(samples))) > 6000:
                        warnings.append("高周波ノイズの可能性があります。")
                    audio_info[audio_id] = (info, warnings)
                info, warnings = audio_info[audio_id]
                turn.update(info, audio_path=f"audio/{audio_id}.wav")
                for warning in warnings:
                    issue("WARNING", index, warning)
                if audio_id in sounds:
                    issue("WARNING", index, "同一音声が使用されています。")
                sounds.add(audio_id)
            except (KeyError, ValueError, wave.Error, EOFError):
                issue("FAIL", index, "WAVが欠損または破損しています。")
        if turn["reference_text"] in texts:
            issue("WARNING", index, "同一の正解発話があります。")
        texts.add(turn["reference_text"])
        validated.append(turn)
    for positions in order.values():
        start = min(positions)[0]
        if start not in (0, 1) or sorted(n for n, _ in positions) != list(range(start, start + len(positions))):
            for _, row in positions:
                issue("FAIL", row, "Turn Indexは会話ごとに0または1から始まる連番にしてください。")
    counts = Counter(issue["severity"] for issue in issues)
    summary = {
        "status": "FAIL" if counts["FAIL"] else "PASS", "issues": issues,
        "conversations": len(order), "turns": len(rows), "duration_ms": sum(turn.get("duration_ms", 0) for turn in validated),
        "complete": sum(all(row not in failed for _, row in positions) for positions in order.values()),
    }
    return summary, sorted(validated, key=lambda turn: (turn["conversation_id"], turn["turn_index"]))
