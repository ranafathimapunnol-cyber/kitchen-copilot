#!/usr/bin/env bash
# Migrate a FRESH, EMPTY, DISPOSABLE test database (GitHub Actions service
# container, or a throwaway local container) from base to head.
#
# Three migrations carry an authorization guard, because the API container
# runs "alembic upgrade head" at start and must never apply them to a
# database with real records by accident:
#   d5e8f0b2a314 (M1) needs KC_AUTHORIZE_M1=d5e8f0b2a314
#   e2b7c4d9a5f1 (M2) needs KC_AUTHORIZE_MIGRATION=e2b7c4d9a5f1
#   a7d3e9b1c4f2 (M3) needs KC_AUTHORIZE_MIGRATION=a7d3e9b1c4f2
#   c3e8a5f1b7d9 (M4) needs KC_AUTHORIZE_MIGRATION=c3e8a5f1b7d9
#   d9f1b3a7c5e2 (M5) needs KC_AUTHORIZE_MIGRATION=d9f1b3a7c5e2
#   f6b2d8e4a1c9 (M6) needs KC_AUTHORIZE_MIGRATION=f6b2d8e4a1c9
#   a1f5c7e3b9d2 (M7) needs KC_AUTHORIZE_MIGRATION=a1f5c7e3b9d2
#   b2c6d8f0a4e1 (M8) needs KC_AUTHORIZE_MIGRATION=b2c6d8f0a4e1
#   c8d4f2a6e1b3 (M9) needs KC_AUTHORIZE_MIGRATION=c8d4f2a6e1b3
#   d4a7e1c9b2f5 (M10) needs KC_AUTHORIZE_MIGRATION=d4a7e1c9b2f5
# M2 and M3 share one variable that must equal the revision being applied,
# so no single "alembic upgrade head" can pass both. This script first proves
# the guards still refuse, then applies each guarded revision on its own with
# its exact variable set for that one command only.
#
# Safety: it refuses unless (1) it runs in CI (CI=true, set by GitHub
# Actions) or KC_DISPOSABLE_DATABASE=yes is given explicitly, (2) DATABASE_URL
# is set in the environment (never taken from a .env file), and (3) the target
# database has no tables at all. It is not a tool for real databases.
set -euo pipefail
cd "$(dirname "$0")/.."

unset KC_AUTHORIZE_M1 KC_AUTHORIZE_MIGRATION

if [ "${CI:-}" != "true" ] && [ "${KC_DISPOSABLE_DATABASE:-}" != "yes" ]; then
  echo "Refusing: not in CI. For a throwaway local database set KC_DISPOSABLE_DATABASE=yes." >&2
  exit 1
fi
if [ -z "${DATABASE_URL:-}" ]; then
  echo "Refusing: DATABASE_URL must be set explicitly (a .env file is never used here)." >&2
  exit 1
fi
tables=$(python - <<'PY'
import os
from sqlalchemy import create_engine, inspect
engine = create_engine(os.environ["DATABASE_URL"])
print(len(inspect(engine).get_table_names()))
engine.dispose()
PY
)
if [ "$tables" != "0" ]; then
  echo "Refusing: the target database already has $tables table(s); this script is for an empty CI database." >&2
  exit 1
fi

expect_refusal() {
  # $1 = description; rest = command. Passes only if the command fails with
  # the guard's "is not authorized" message.
  local what="$1"; shift
  local out
  if out=$("$@" 2>&1); then
    echo "FAIL: $what succeeded without authorization" >&2
    exit 1
  fi
  if ! grep -q "is not authorized" <<<"$out"; then
    echo "FAIL: $what failed for another reason:" >&2
    echo "$out" | tail -20 >&2
    exit 1
  fi
  echo "ok: $what refused (not authorized)"
}

current() { alembic current 2>/dev/null | awk '{print $1}' | head -1; }

if [ -n "$(current)" ]; then
  echo "Refusing: the database already has migration revision $(current); this script is for an empty CI database." >&2
  exit 1
fi

# 1. The guards refuse without (or with the wrong) authorization, and nothing
#    is left half-applied.
expect_refusal "M1 without KC_AUTHORIZE_M1" alembic upgrade head
expect_refusal "M1 with a wrong KC_AUTHORIZE_M1" env KC_AUTHORIZE_M1=wrong alembic upgrade head
[ -z "$(current)" ] || { echo "FAIL: a refused M1 left revision $(current) behind" >&2; exit 1; }
echo "ok: refused M1 left the database empty (rolled back)"

alembic upgrade c4d7e9a1f203
KC_AUTHORIZE_M1=d5e8f0b2a314 alembic upgrade d5e8f0b2a314
expect_refusal "M2 without KC_AUTHORIZE_MIGRATION" alembic upgrade e2b7c4d9a5f1
expect_refusal "M2 with M3's value" env KC_AUTHORIZE_MIGRATION=a7d3e9b1c4f2 alembic upgrade e2b7c4d9a5f1
[ "$(current)" = "d5e8f0b2a314" ] || { echo "FAIL: revision moved after a refused M2" >&2; exit 1; }

KC_AUTHORIZE_MIGRATION=e2b7c4d9a5f1 alembic upgrade e2b7c4d9a5f1
expect_refusal "M3 without KC_AUTHORIZE_MIGRATION" alembic upgrade a7d3e9b1c4f2
expect_refusal "M3 with M2's value" env KC_AUTHORIZE_MIGRATION=e2b7c4d9a5f1 alembic upgrade a7d3e9b1c4f2
[ "$(current)" = "e2b7c4d9a5f1" ] || { echo "FAIL: revision moved after a refused M3" >&2; exit 1; }

# 2. Authorized, one guarded revision at a time, then any later unguarded ones.
KC_AUTHORIZE_MIGRATION=a7d3e9b1c4f2 alembic upgrade a7d3e9b1c4f2
expect_refusal "M4 without KC_AUTHORIZE_MIGRATION" alembic upgrade c3e8a5f1b7d9
expect_refusal "M4 with M3's value" env KC_AUTHORIZE_MIGRATION=a7d3e9b1c4f2 alembic upgrade c3e8a5f1b7d9
[ "$(current)" = "a7d3e9b1c4f2" ] || { echo "FAIL: revision moved after a refused M4" >&2; exit 1; }
KC_AUTHORIZE_MIGRATION=c3e8a5f1b7d9 alembic upgrade c3e8a5f1b7d9
expect_refusal "M5 without KC_AUTHORIZE_MIGRATION" alembic upgrade d9f1b3a7c5e2
expect_refusal "M5 with M4's value" env KC_AUTHORIZE_MIGRATION=c3e8a5f1b7d9 alembic upgrade d9f1b3a7c5e2
[ "$(current)" = "c3e8a5f1b7d9" ] || { echo "FAIL: revision moved after a refused M5" >&2; exit 1; }
KC_AUTHORIZE_MIGRATION=d9f1b3a7c5e2 alembic upgrade d9f1b3a7c5e2
expect_refusal "M6 without KC_AUTHORIZE_MIGRATION" alembic upgrade f6b2d8e4a1c9
expect_refusal "M6 with M5's value" env KC_AUTHORIZE_MIGRATION=d9f1b3a7c5e2 alembic upgrade f6b2d8e4a1c9
[ "$(current)" = "d9f1b3a7c5e2" ] || { echo "FAIL: revision moved after a refused M6" >&2; exit 1; }
KC_AUTHORIZE_MIGRATION=f6b2d8e4a1c9 alembic upgrade f6b2d8e4a1c9
expect_refusal "M7 without KC_AUTHORIZE_MIGRATION" alembic upgrade a1f5c7e3b9d2
expect_refusal "M7 with M6's value" env KC_AUTHORIZE_MIGRATION=f6b2d8e4a1c9 alembic upgrade a1f5c7e3b9d2
[ "$(current)" = "f6b2d8e4a1c9" ] || { echo "FAIL: revision moved after a refused M7" >&2; exit 1; }
KC_AUTHORIZE_MIGRATION=a1f5c7e3b9d2 alembic upgrade a1f5c7e3b9d2
expect_refusal "M8 without KC_AUTHORIZE_MIGRATION" alembic upgrade b2c6d8f0a4e1
expect_refusal "M8 with M7's value" env KC_AUTHORIZE_MIGRATION=a1f5c7e3b9d2 alembic upgrade b2c6d8f0a4e1
[ "$(current)" = "a1f5c7e3b9d2" ] || { echo "FAIL: revision moved after a refused M8" >&2; exit 1; }
KC_AUTHORIZE_MIGRATION=b2c6d8f0a4e1 alembic upgrade b2c6d8f0a4e1
expect_refusal "M9 without KC_AUTHORIZE_MIGRATION" alembic upgrade c8d4f2a6e1b3
expect_refusal "M9 with M8's value" env KC_AUTHORIZE_MIGRATION=b2c6d8f0a4e1 alembic upgrade c8d4f2a6e1b3
[ "$(current)" = "b2c6d8f0a4e1" ] || { echo "FAIL: revision moved after a refused M9" >&2; exit 1; }
KC_AUTHORIZE_MIGRATION=c8d4f2a6e1b3 alembic upgrade c8d4f2a6e1b3
expect_refusal "M10 without KC_AUTHORIZE_MIGRATION" alembic upgrade d4a7e1c9b2f5
expect_refusal "M10 with M9's value" env KC_AUTHORIZE_MIGRATION=c8d4f2a6e1b3 alembic upgrade d4a7e1c9b2f5
[ "$(current)" = "c8d4f2a6e1b3" ] || { echo "FAIL: revision moved after a refused M10" >&2; exit 1; }
KC_AUTHORIZE_MIGRATION=d4a7e1c9b2f5 alembic upgrade d4a7e1c9b2f5

# M11: allow OTHER as an alert-rule data source.
expect_refusal "M11 without KC_AUTHORIZE_MIGRATION" alembic upgrade e5f7a9c1b3d6
expect_refusal "M11 with M10's value" env KC_AUTHORIZE_MIGRATION=d4a7e1c9b2f5 alembic upgrade e5f7a9c1b3d6
[ "$(current)" = "d4a7e1c9b2f5" ] || { echo "FAIL: revision moved after a refused M11" >&2; exit 1; }
KC_AUTHORIZE_MIGRATION=e5f7a9c1b3d6 alembic upgrade e5f7a9c1b3d6

# M12: organisation branding.
expect_refusal "M12 without KC_AUTHORIZE_MIGRATION" alembic upgrade b8e2d4f6a1c3
expect_refusal "M12 with M11's value" env KC_AUTHORIZE_MIGRATION=e5f7a9c1b3d6 alembic upgrade b8e2d4f6a1c3
[ "$(current)" = "e5f7a9c1b3d6" ] || { echo "FAIL: revision moved after a refused M12" >&2; exit 1; }
KC_AUTHORIZE_MIGRATION=b8e2d4f6a1c3 alembic upgrade b8e2d4f6a1c3

alembic upgrade head

head=$(alembic heads | awk '{print $1}' | head -1)
[ "$(current)" = "$head" ] || { echo "FAIL: at $(current), expected head $head" >&2; exit 1; }
echo "migrated empty database to head $head"
