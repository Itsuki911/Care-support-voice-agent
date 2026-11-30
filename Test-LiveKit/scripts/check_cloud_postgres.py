"""Read-only PostgreSQL/pgvector preflight for a separate, explicit env file.

The file is never printed or modified. This script does not apply migrations,
read application records, or change the running app's DATABASE_URL.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import psycopg
from psycopg.conninfo import conninfo_to_dict
from dotenv import dotenv_values

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from database.config import normalize_pg_connection_string


def validate_cloud_url(url: str) -> str:
    if not url.strip():
        raise ValueError('DATABASE_URL is missing')
    dsn = normalize_pg_connection_string(url)
    config = conninfo_to_dict(dsn)
    if config.get('sslmode') != 'verify-full':
        raise ValueError('Use sslmode=verify-full for the cloud connection')
    if not config.get('sslrootcert'):
        raise ValueError('Specify the downloaded CA certificate as sslrootcert')
    if not config.get('host') or config.get('host') in ('localhost', '127.0.0.1', '::1'):
        raise ValueError('A remote database host is required')
    return dsn


def check_database(dsn: str) -> dict:
    with psycopg.connect(dsn, connect_timeout=10) as connection:
        with connection.cursor() as cursor:
            cursor.execute('SET TRANSACTION READ ONLY')
            cursor.execute("SELECT current_setting('server_version_num')::integer, current_setting('search_path')")
            version, search_path = cursor.fetchone()
            cursor.execute("SELECT n.nspname, e.extversion FROM pg_extension e JOIN pg_namespace n ON n.oid=e.extnamespace WHERE e.extname = 'vector'")
            extension = cursor.fetchone()
            cursor.execute("SELECT to_regtype('vector') IS NOT NULL, to_regoperator('<=> (vector,vector)') IS NOT NULL, EXISTS (SELECT 1 FROM pg_am WHERE amname = 'hnsw')")
            visible_type, visible_operator, hnsw = cursor.fetchone()
            cursor.execute("SELECT to_regclass('public.alembic_version') IS NOT NULL")
            version_table = cursor.fetchone()[0]
            revisions = []
            if version_table:
                cursor.execute('SELECT version_num FROM public.alembic_version ORDER BY version_num')
                revisions = [row[0] for row in cursor.fetchall()]
            cursor.execute("""
                SELECT DISTINCT CASE WHEN a.grantee = 0 THEN 'PUBLIC' ELSE pg_get_userbyid(a.grantee) END
                FROM pg_default_acl d
                LEFT JOIN pg_namespace n ON n.oid = d.defaclnamespace
                CROSS JOIN LATERAL aclexplode(d.defaclacl) a
                WHERE d.defaclrole = (SELECT oid FROM pg_roles WHERE rolname = current_user)
                  AND (d.defaclnamespace = 0 OR n.nspname = 'public') AND d.defaclobjtype = 'r'
                  AND (a.grantee = 0 OR pg_get_userbyid(a.grantee) IN ('anon', 'authenticated'))
                ORDER BY 1
            """)
            broad_default_roles = [row[0] for row in cursor.fetchall()]
            cursor.execute("""
                SELECT DISTINCT grantee
                FROM information_schema.role_table_grants
                WHERE table_schema = 'public'
                  AND table_name IN ('users', 'conversations', 'memories', 'memory_history',
                    'mem0_memories', 'mem0_memory_id_map', 'rag_corpora', 'rag_documents',
                    'rag_chunks', 'secretary_employees', 'secretary_events', 'secretary_tasks')
                  AND grantee IN ('anon', 'authenticated', 'PUBLIC')
                ORDER BY 1
            """)
            broad_existing_roles = [row[0] for row in cursor.fetchall()]
            return {
                'postgres_major': version // 10000,
                'search_path': search_path,
                'vector_schema': extension[0] if extension else None,
                'vector_version': extension[1] if extension else None,
                'vector_type_visible': visible_type,
                'vector_cosine_operator_visible': visible_operator,
                'hnsw_available': hnsw,
                'alembic_revisions': revisions,
                'broad_default_table_roles': broad_default_roles,
                'broad_existing_table_roles': broad_existing_roles,
            }


def main() -> int:
    parser = argparse.ArgumentParser(description='Read-only cloud PostgreSQL compatibility check')
    parser.add_argument('--env-file', type=Path, required=True, help='Private env file containing DATABASE_URL')
    args = parser.parse_args()
    if not args.env_file.is_file():
        print('設定ファイルが見つかりません。', file=sys.stderr)
        return 2
    try:
        settings = dotenv_values(args.env_file)
        dsn = validate_cloud_url(settings.get('DATABASE_URL') or '')
        result = check_database(dsn)
    except ValueError as exc:
        # Validation messages are fixed strings; do not print driver errors or the URL.
        print('接続設定が不正です。sslmode と CA 証明書の設定を確認してください。', file=sys.stderr)
        return 2
    except Exception:
        print('DB に接続できません。接続先、認証、TLS、ネットワークを確認してください。', file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if result['broad_default_table_roles'] or result['broad_existing_table_roles']:
        print('public スキーマの API ロールへの権限を見直してからマイグレーションしてください。', file=sys.stderr)
        return 1
    if not (result['vector_schema'] and result['vector_type_visible'] and result['vector_cosine_operator_visible'] and result['hnsw_available']):
        print('pgvector または search_path を確認してください。', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
