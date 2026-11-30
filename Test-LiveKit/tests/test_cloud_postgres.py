from pathlib import Path
import sys
from unittest.mock import MagicMock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from database.test_db_guard import validate_separate_test_database
from scripts.check_cloud_postgres import validate_cloud_url, check_database


def test_test_database_must_be_separate():
    with pytest.raises(ValueError):
        validate_separate_test_database('postgresql://another@127.0.0.1:5432/care', 'postgresql://user@localhost:5432/care')
    with pytest.raises(ValueError):
        validate_separate_test_database('postgresql://postgres.abcdefghijklmnopqrst@aws-1.pooler.supabase.com:5432/postgres', 'postgresql://app@db.abcdefghijklmnopqrst.supabase.co:5432/postgres')
    validate_separate_test_database('postgresql://user@localhost:5432/care_test', 'postgresql://user@localhost:5432/care')
    with pytest.raises(ValueError):
        validate_separate_test_database('', 'postgresql://user@localhost/care')


def test_remote_preflight_requires_verified_tls():
    with pytest.raises(ValueError):
        validate_cloud_url('postgresql://user:secret@example.test/db?sslmode=require')
    with pytest.raises(ValueError):
        validate_cloud_url('postgresql://user:secret@localhost/db?sslmode=verify-full&sslrootcert=/tmp/ca.crt')
    dsn = validate_cloud_url('postgresql+psycopg://user:secret@example.test/db?sslmode=verify-full&sslrootcert=/tmp/ca.crt')
    assert dsn.startswith('postgresql://')


def test_preflight_checks_extension_and_migration_metadata(monkeypatch):
    cursor = MagicMock()
    cursor.fetchone.side_effect = [(170012, 'public, extensions'), ('extensions', '0.8.2'), (True, True, True), (True,)]
    cursor.fetchall.side_effect = [[('0004_mem0_memory_schema',)], [('anon',), ('authenticated',)], []]
    cursor.__enter__.return_value = cursor
    connection = MagicMock()
    connection.__enter__.return_value = connection
    connection.cursor.return_value = cursor
    monkeypatch.setattr('scripts.check_cloud_postgres.psycopg.connect', lambda *args, **kwargs: connection)
    result = check_database('postgresql://example')
    assert result['postgres_major'] == 17
    assert result['vector_schema'] == 'extensions'
    assert result['vector_cosine_operator_visible'] is True
    assert result['alembic_revisions'] == ['0004_mem0_memory_schema']
    assert result['broad_default_table_roles'] == ['anon', 'authenticated']
    assert result['broad_existing_table_roles'] == []
    assert cursor.execute.call_args_list[0].args[0] == 'SET TRANSACTION READ ONLY'


def test_profile_runner_overrides_only_database_url(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from scripts.run_with_cloud_db import launch
    env_file = tmp_path / 'profile.env'
    env_file.write_text('DATABASE_URL=postgresql://user:secret@example.test/db?sslmode=verify-full&sslrootcert=/tmp/ca.crt\nUNRELATED_SECRET=do-not-import\n', encoding='utf-8')
    calls = []
    def run(command, *, env, check):
        calls.append((command, env, check))
        return SimpleNamespace(returncode=0)
    monkeypatch.setattr('scripts.run_with_cloud_db.subprocess.run', run)
    assert launch(env_file, ['--', 'python', '-V']) == 0
    assert calls[0][0] == ['python', '-V']
    assert calls[0][1]['DATABASE_URL'].startswith('postgresql://')
    assert 'UNRELATED_SECRET' not in calls[0][1]
    with pytest.raises(ValueError):
        launch(env_file, [])
