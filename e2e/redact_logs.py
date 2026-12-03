#!/usr/bin/env python3
"""Mask secrets in service logs before they leave the machine, then prove none are left.

Usage:
  python3 e2e/redact_logs.py [--env-file deploy/compose/.env] LOG_DIR
  python3 e2e/redact_logs.py --show FILE

The secret values come from the compose settings file (only the names below
are read) and from the provider key variables in the environment. Every
occurrence in every file under LOG_DIR is replaced, key-like strings are
masked too (see e2e_support/redaction.py), and each file is read again to
check that no known value is left. The exit code is 1 when a check fails or
no secret values were found to check against, so a workflow can upload the
logs only when this succeeds. Nothing secret is printed: only file names and
counts.

--show prints one file with key-like strings masked, for command output that
is only shown when the command failed.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from e2e_support import redaction
from e2e_support.settings import PROVIDER_KEY_NAMES, read_env_file

# Every secret in deploy/compose/.env (apps/docs/src/content/docs/self-hosting/security.md),
# plus the anon keys, which are public but look like credentials.
SECRET_NAMES = (
    "SUPABASE_SERVICE_ROLE_KEY",
    "SUPABASE_JWT_SECRET",
    "SUPABASE_ANON_KEY",
    "VITE_SUPABASE_ANON_KEY",
    "ENGINE_INTERNAL_MCP_SECRET",
    "VISIBILITY_WORKER_SECRET",
    "SCHEDULER_SECRET",
    "MCP_OAUTH_CLIENT_SECRET",
    "SMTP_PASSWORD",
    *PROVIDER_KEY_NAMES,
)


def collect_secrets(env_file: str | None) -> list[str]:
    values: list[str] = []
    if env_file:
        values += [value for value in read_env_file(env_file, SECRET_NAMES).values() if value]
    values += [os.environ[name] for name in PROVIDER_KEY_NAMES if os.environ.get(name)]
    return values


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("log_dir", type=Path, nargs="?")
    parser.add_argument("--env-file", default=None)
    parser.add_argument("--show", type=Path, default=None)
    args = parser.parse_args()

    if args.show is not None:
        redaction.register_all(collect_secrets(args.env_file))
        print(redaction.mask(args.show.read_text(encoding="utf-8", errors="replace")))
        return 0
    if args.log_dir is None:
        parser.error("LOG_DIR is required unless --show is given")

    secrets = collect_secrets(args.env_file)
    if not secrets:
        print("No secret values were found to check the logs against; not marking them safe.")
        return 1
    redaction.register_all(secrets)

    files = sorted(path for path in args.log_dir.rglob("*") if path.is_file())
    failed = False
    for path in files:
        original = path.read_text(encoding="utf-8", errors="replace")
        masked = redaction.mask(original)
        path.write_text(masked, encoding="utf-8")
        if redaction.contains_known_secret(path.read_text(encoding="utf-8", errors="replace")):
            print(f"{path}: a secret is still present; deleting the file.")
            path.unlink()
            failed = True
            continue
        changed = sum(
            1 for before, after in zip(original.splitlines(), masked.splitlines(), strict=False) if before != after
        )
        print(f"{path}: checked, {changed} lines masked.")
    print(f"Checked {len(files)} files against {len(secrets)} secret values.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
