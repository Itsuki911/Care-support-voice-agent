"""非公開の Drive ファイルと PostgreSQL の Dataset メタデータ。"""

from io import BytesIO
import json
import re
from pathlib import Path
import os

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaIoBaseUpload

from evaluations.dataset_schema import digest, json_bytes, read_input, to_parquet, validate

BASE_DIR = Path(__file__).resolve().parents[1]
DRIVE_SCOPES = ["https://www.googleapis.com/auth/drive"]
DEFAULT_DRIVE_PARENT = "1zjnGGSarzoBEHeFPaJZrHvZkTzAEgsG1"
FOLDER = "application/vnd.google-apps.folder"
MAX_VERSION_AUDIO = 64 * 1024 * 1024


def connect():
    dsn = os.getenv("DATASET_DATABASE_URL") or os.getenv("DATABASE_URL")
    if not dsn:
        raise RuntimeError("DATASET_DATABASE_URLを設定してください。")
    return psycopg.connect(dsn.replace("postgresql+psycopg://", "postgresql://", 1),
                           row_factory=dict_row, connect_timeout=5)


def token_path():
    return BASE_DIR / os.getenv("DATASET_DRIVE_TOKEN_FILE", ".secrets/dataset-drive-token.json")


class DriveStorage:
    def __init__(self):
        credentials = Credentials.from_authorized_user_file(str(token_path()), DRIVE_SCOPES)
        service = build("drive", "v3", credentials=credentials, cache_discovery=False)
        self.files = service.files()
        self.permissions = service.permissions()

    def dataset_root(self):
        parent = os.getenv("DATASET_DRIVE_PARENT_ID", DEFAULT_DRIVE_PARENT)
        if not re.fullmatch(r"[A-Za-z0-9_-]+", parent):
            raise ValueError("Driveの保存先にはフォルダIDを指定してください。")
        source = self.files.get(fileId=parent, fields="mimeType,trashed,capabilities(canAddChildren)",
                                supportsAllDrives=True).execute()
        if source.get("trashed") or source["mimeType"] != FOLDER or not source["capabilities"]["canAddChildren"]:
            raise ValueError("指定Driveフォルダへの追加権限が必要です。")
        query = (f"'{parent}' in parents and trashed = false and mimeType = '{FOLDER}' "
                 "and appProperties has { key='datasetStudio' and value='root' }")
        candidates = self.files.list(q=query, fields="files(id),nextPageToken", pageSize=100,
                                     supportsAllDrives=True, includeItemsFromAllDrives=True).execute()
        if candidates.get("nextPageToken") or len(candidates["files"]) > 1:
            raise ValueError("DriveにDataset Studioの保存フォルダが複数あります。")
        if candidates["files"]:
            root = candidates["files"][0]["id"]
        else:
            root = self.files.create(
                body={"name": "Voice-Agent-Datasets", "mimeType": FOLDER, "parents": [parent],
                      "appProperties": {"datasetStudio": "root"}},
                fields="id", supportsAllDrives=True,
            ).execute()["id"]
        current = self.files.get(fileId=root, fields="inheritedPermissionsDisabled,capabilities(canShare)",
                                 supportsAllDrives=True).execute()
        if not current.get("inheritedPermissionsDisabled"):
            current = self.files.update(fileId=root, body={"inheritedPermissionsDisabled": True},
                                        fields="inheritedPermissionsDisabled,capabilities(canShare)", supportsAllDrives=True).execute()
        if not current.get("inheritedPermissionsDisabled"):
            raise ValueError("Drive保存先の継承アクセスを制限できません。")
        if not current.get("capabilities", {}).get("canShare"):
            raise ValueError("Drive保存先の共有権限を確認できるアカウントで認証してください。")
        page = None
        while True:
            result = self.permissions.list(fileId=root, fields="permissions(type,view),nextPageToken",
                                           pageToken=page, supportsAllDrives=True).execute()
            if any(item["type"] in ("anyone", "domain") and item.get("view") != "metadata"
                   for item in result.get("permissions", [])):
                raise ValueError("Drive保存先に公開権限があるため公開を中止しました。")
            page = result.get("nextPageToken")
            if not page:
                return root

    def get(self, file_id):
        try:
            return self.files.get_media(fileId=file_id, supportsAllDrives=True).execute()
        except HttpError as exc:
            if exc.resp.status == 404:
                raise KeyError(file_id) from exc
            raise

    def ensure(self, name, parent=None, data=None, mime=FOLDER):
        # 呼び出し元の Dataset ロックで同じ階層への書き込みを直列化する。
        query = f"'{parent or 'root'}' in parents and name = '{name}' and trashed = false"
        response = self.files.list(q=query, fields="files(id,mimeType,sha256Checksum)", pageSize=100,
                                   supportsAllDrives=True, includeItemsFromAllDrives=True).execute()
        for file in response["files"]:
            if file["mimeType"] == mime and (data is None or file.get("sha256Checksum") == digest(data)):
                return file["id"]
        metadata = {"name": name, "mimeType": mime, "parents": [parent] if parent else ["root"]}
        media = MediaIoBaseUpload(BytesIO(data), mimetype=mime) if data is not None else None
        return self.files.create(body=metadata, media_body=media, fields="id", supportsAllDrives=True).execute()["id"]


VERSION_SQL = """
    SELECT v.*, d.name, d.description, d.category, d.purpose, d.language, d.consent
    FROM studio_version v JOIN studio_dataset d ON d.id = v.dataset_id
"""


def get_version(db, version_id, *, lock=False):
    row = db.execute(VERSION_SQL + " WHERE v.id = %s" + (" FOR UPDATE OF d, v" if lock else ""),
                     (version_id,)).fetchone()
    if row is None:
        raise KeyError("Version")
    return row


def get_audio(db, dataset_id, audio_id, store=None):
    row = db.execute("SELECT wav, drive_id FROM studio_audio WHERE dataset_id = %s AND id = %s",
                     (dataset_id, audio_id)).fetchone()
    if row is None:
        raise KeyError(audio_id)
    return bytes(row["wav"]) if row["wav"] is not None else (store or DriveStorage()).get(row["drive_id"])


def cache_audio(db, dataset_id, audio_id, wav):
    db.execute("INSERT INTO studio_audio (dataset_id,id,wav) VALUES (%s,%s,%s) ON CONFLICT DO NOTHING",
               (dataset_id, audio_id, wav))


def is_hf_version(version: dict) -> bool:
    files = version.get("files")
    return isinstance(files, dict) and files.get("storage") == "huggingface"


def publish(db, version, storage):
    dataset_id, version_id = version["dataset_id"], version["id"]
    hf_mode = is_hf_version(version)
    summary, rows = validate(version["rows"], version["category"], version["purpose"],
                             lambda aid: get_audio(db, dataset_id, aid, None if hf_mode else storage))
    db.execute("UPDATE studio_version SET validation = %s WHERE id = %s", (Jsonb(summary), version_id))
    if summary["status"] != "PASS":
        return summary
    if summary["duration_ms"] > 30 * 60 * 1000:
        raise ValueError("音声の合計は30分以内にしてください。")
    db.execute("SELECT pg_advisory_xact_lock(572618365)")

    if hf_mode:
        # Hugging Face Hub 経由は Google Drive へ保存せず、固定コミット SHA 参照と検証済み行メタデータのみを保持する。
        for row in rows:
            row.update(dataset_id=str(dataset_id), version_id=str(version_id),
                       source=version["source"], created_at=version["created_at"].isoformat())
        hf_files = {
            **version["files"],
            "storage": "huggingface",
            "conversations": summary["conversations"],
            "turns": summary["turns"],
            "duration_ms": summary["duration_ms"],
        }
        db.execute("""
            UPDATE studio_run SET state = 'Superseded'
            WHERE state IN ('Quoted','Queued') AND version_id IN (
                SELECT id FROM studio_version WHERE dataset_id = %s AND state = 'Published'
            )
        """, (dataset_id,))
        db.execute("UPDATE studio_version SET state = 'Archived' WHERE dataset_id = %s AND state = 'Published'",
                   (dataset_id,))
        db.execute("UPDATE studio_version SET state = 'Published', files = %s, rows = %s WHERE id = %s",
                   (Jsonb(hf_files), Jsonb(rows), version_id))
        db.execute("DELETE FROM studio_audio WHERE dataset_id = %s AND drive_id IS NULL", (dataset_id,))
        return summary

    root = storage.dataset_root()
    dataset = storage.ensure(str(dataset_id), root)
    folder = storage.ensure(f"v{version['number']}", storage.ensure("versions", dataset))
    audio_files = {}
    total_bytes = 0
    for row in rows:
        aid = row.get("audio_id")
        if aid and aid not in audio_files:
            audio_folder = storage.ensure("audio", dataset)
            wav = get_audio(db, dataset_id, aid, storage)
            total_bytes += len(wav)
            if total_bytes > MAX_VERSION_AUDIO:
                raise ValueError("公開版の音声容量は64 MiB以下にしてください。")
            fid = storage.ensure(f"{aid}.wav", audio_folder, wav, "audio/wav")
            audio_files[aid] = fid
            db.execute("UPDATE studio_audio SET drive_id = %s, wav = NULL WHERE dataset_id = %s AND id = %s",
                       (fid, dataset_id, aid))
        row.update(dataset_id=str(dataset_id), version_id=str(version_id),
                   source=version["source"], created_at=version["created_at"].isoformat())
    parquet = to_parquet(rows)
    manifest = json_bytes({
        "schema_version": 1, "dataset_id": str(dataset_id), "version_id": str(version_id),
        "version": version["number"], "conversations": summary["conversations"], "turns": summary["turns"],
        "duration_ms": summary["duration_ms"], "parquet_sha256": digest(parquet),
        "audio": {f"audio/{aid}.wav": aid for aid in audio_files},
    })
    files = {
        "parquet": storage.ensure("dataset.parquet", folder, parquet, "application/octet-stream"),
        "manifest": storage.ensure("manifest.json", folder, manifest, "application/json"),
        "manifest_sha256": digest(manifest), "audio": audio_files,
    }
    db.execute("""
        UPDATE studio_run SET state = 'Superseded'
        WHERE state IN ('Quoted','Queued') AND version_id IN (
            SELECT id FROM studio_version WHERE dataset_id = %s AND state = 'Published'
        )
    """, (dataset_id,))
    db.execute("UPDATE studio_version SET state = 'Archived' WHERE dataset_id = %s AND state = 'Published'",
               (dataset_id,))
    db.execute("UPDATE studio_version SET state = 'Published', files = %s, rows = '[]' WHERE id = %s",
               (Jsonb(files), version_id))
    db.execute("DELETE FROM studio_audio WHERE dataset_id = %s AND drive_id IS NULL", (dataset_id,))
    return summary


def _load_hf_audio(files: dict, rows: list[dict]) -> dict[str, bytes]:
    from evaluations.dataset_hf import fetch_hf_audio_bytes, fetch_hf_rows
    from evaluations.dataset_schema import convert_audio

    needed = {row["audio_id"] for row in rows if row.get("audio_id")}
    if not needed:
        return {}
    mapping = files.get("mapping") or {}
    audio_col = mapping.get("audio")
    if not audio_col:
        return {}
    fetched = fetch_hf_rows(
        files["repo_id"],
        config=files.get("config"),
        split=files.get("split") or "train",
        max_rows=int(files.get("max_rows") or len(rows) or 50),
        revision=files.get("revision"),
    )
    audio: dict[str, bytes] = {}
    total_bytes = 0
    for raw_row in fetched["rows"]:
        ref = raw_row.get(audio_col)
        if isinstance(ref, dict) and set(ref) <= {"bytes", "path"}:
            raw_bytes = ref.get("bytes")
            if not raw_bytes and isinstance(ref.get("path"), str):
                raw_bytes = fetch_hf_audio_bytes(files["repo_id"], files.get("revision") or "main", ref["path"])
        elif isinstance(ref, bytes):
            raw_bytes = ref
        elif isinstance(ref, str) and ref:
            raw_bytes = fetch_hf_audio_bytes(files["repo_id"], files.get("revision") or "main", ref)
        else:
            raw_bytes = None
        if not raw_bytes:
            continue
        aid, wav = convert_audio(raw_bytes)
        if aid in needed and aid not in audio:
            total_bytes += len(wav)
            if total_bytes > MAX_VERSION_AUDIO:
                raise ValueError("公開版の音声容量が64 MiBを超えています。")
            audio[aid] = wav
    missing = needed - set(audio)
    if missing:
        raise ValueError("Hugging Face から一部の音声データを取得できませんでした。")
    return audio


def load_published(version, storage, *, with_audio=False):
    files = version["files"]
    if is_hf_version(version):
        rows = list(version.get("rows") or [])
        if not with_audio:
            return rows, {}
        if int(files.get("duration_ms") or 0) > 30 * 60 * 1000:
            raise ValueError("音声の合計は30分以内にしてください。")
        return rows, _load_hf_audio(files, rows)
    manifest_data = storage.get(files["manifest"])
    if digest(manifest_data) != files["manifest_sha256"]:
        raise ValueError("manifestの整合性を確認できません。")
    manifest = json.loads(manifest_data)
    parquet = storage.get(files["parquet"])
    if (manifest["schema_version"] != 1 or manifest["version_id"] != str(version["id"])
            or manifest["dataset_id"] != str(version["dataset_id"]) or digest(parquet) != manifest["parquet_sha256"]):
        raise ValueError("Parquetの整合性を確認できません。")
    rows = read_input("dataset.parquet", parquet)
    refs = {row["audio_path"]: row["audio_id"] for row in rows if row["audio_id"]}
    if (len(rows) != manifest["turns"] or refs != manifest["audio"]
            or set(refs.values()) != set(files["audio"])):
        raise ValueError("音声参照の整合性を確認できません。")
    audio = {}
    if with_audio:
        if manifest["duration_ms"] > 30 * 60 * 1000:
            raise ValueError("音声の合計は30分以内にしてください。")
        total_bytes = 0
        for aid, fid in files["audio"].items():
            data = storage.get(fid)
            if digest(data) != aid:
                raise ValueError("WAVの整合性を確認できません。")
            total_bytes += len(data)
            if total_bytes > MAX_VERSION_AUDIO:
                raise ValueError("公開版の音声容量が64 MiBを超えています。")
            audio[aid] = data
    return rows, audio
