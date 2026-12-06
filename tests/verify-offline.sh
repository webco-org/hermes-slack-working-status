#!/usr/bin/env bash
# Export tracked core source; never run gateway imports against a live checkout.
set -euo pipefail
if [[ $# -lt 3 || $# -gt 5 ]]; then
  printf 'Usage: %s CORE_CHECKOUT EXISTING_PYTHON OWNED_SCRATCH [REF] [TEST_SELECTOR]\n' "$0" >&2
  exit 2
fi
core=$(realpath -e "$1")
python=$(realpath -s -e "$2")
scratch=$(realpath -e "$3")
ref=${4:-HEAD}
selector=${5:-}
[[ -f "$core/hermes_cli/plugins.py" && -x "$python" ]]
[[ -d "$scratch" && -O "$scratch" && "$scratch" != /tmp && "$scratch" != /var/tmp ]]
here=$(cd -- "$(dirname -- "$0")" && pwd -P)
fixture=$(mktemp -d "$scratch/slack-status-test.XXXXXXXX")
mkdir "$fixture/home" "$fixture/custom-state" "$fixture/core"
revision=$(git -C "$core" rev-parse --verify "$ref^{commit}")
[[ -z $(git -C "$core" ls-tree -r --name-only "$revision" -- .env auth.json) ]]
printf 'Fixture: %s\nCore revision: %s\n' "$fixture" "$revision"
git -C "$core" archive --format=tar "$revision" -o "$fixture/source.tar"
tar -xf "$fixture/source.tar" -C "$fixture/core"
# This suite deliberately does not rely on version_info or a fabricated stamp:
# the plugin's source-contract gate, not requires_hermes, decides admission.
sha256sum "$fixture/source.tar"
cd "$fixture"
test_args=("$fixture/core")
[[ -z "$selector" ]] || test_args+=("$selector")
/usr/bin/time -f 'Test wall seconds: %e; exit: %x' timeout 120 env -i \
  PATH=/usr/bin:/bin LANG=C.UTF-8 TZ=UTC HOME="$fixture/home" \
  HERMES_HOME="$fixture/custom-state" TMPDIR="$fixture" TMP="$fixture" TEMP="$fixture" \
  HERMES_DISABLE_LAZY_INSTALLS=1 HERMES_ENABLE_PROJECT_PLUGINS=0 \
  STATUS_BASELINE="${STATUS_BASELINE:-0}" \
  "$python" -I -B "$here/offline.py" "${test_args[@]}" 2>&1 | tee "$fixture/result.log"
# Retain this invocation's evidence for the caller; never clean another root.
