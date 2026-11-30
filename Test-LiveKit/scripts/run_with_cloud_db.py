"""Run an existing local command with only DATABASE_URL from a private profile.

This leaves .env unchanged and never prints the connection string.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

from dotenv import dotenv_values

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.check_cloud_postgres import validate_cloud_url


def launch(env_file: Path, command: list[str]) -> int:
    if not env_file.is_file():
        raise ValueError('private database profile is missing')
    if command and command[0] == '--':
        command = command[1:]
    if not command:
        raise ValueError('command is required')
    # Only the DB URL is inherited. Secrets in other profile fields are ignored.
    data = dotenv_values(env_file)
    dsn = validate_cloud_url(data.get('DATABASE_URL') or '')
    env = os.environ.copy()
    env['DATABASE_URL'] = dsn
    return subprocess.run(command, env=env, check=False).returncode


def main() -> int:
    parser = argparse.ArgumentParser(description='Run a local command using an explicit cloud database profile')
    parser.add_argument('--env-file', type=Path, required=True)
    parser.add_argument('command', nargs=argparse.REMAINDER)
    args = parser.parse_args()
    try:
        return launch(args.env_file, args.command)
    except (ValueError, OSError):
        print('設定ファイル、TLS 設定、または起動コマンドを確認してください。', file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
