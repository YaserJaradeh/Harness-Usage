#!/bin/sh
dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
if ! command -v uv >/dev/null 2>&1; then
  echo "harness-usage requires uv: https://docs.astral.sh/uv/" >&2
  exit 127
fi
exec uv run --project "$dir" --quiet harness-usage "$@"
