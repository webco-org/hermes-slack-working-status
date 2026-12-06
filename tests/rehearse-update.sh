#!/usr/bin/env bash
# OFFLINE simulation: source exports swap; same external plugin and custom home.
set -euo pipefail
if [[ $# -lt 3 || $# -gt 5 ]]; then
  printf 'Usage: %s CORE_CHECKOUT EXISTING_PYTHON OWNED_SCRATCH [OLD_REF] [NEW_REF]\n' "$0" >&2
  exit 2
fi
core=$(realpath -e "$1")
python=$(realpath -s -e "$2")
scratch=$(realpath -e "$3")
old=${4:-53c4361cffaf9964d4f76278e49cf36175dbaf7c}
new=${5:-a9994c56650480a17dd16d448819010c86a986d9}
[[ -f "$core/hermes_cli/plugins.py" && -x "$python" ]]
[[ -d "$scratch" && -O "$scratch" && "$scratch" != /tmp && "$scratch" != /var/tmp ]]
here=$(cd -- "$(dirname -- "$0")" && pwd -P)
fixture=$(mktemp -d "$scratch/slack-status-replacement.XXXXXXXX")
mkdir "$fixture/home" "$fixture/custom-state" "$fixture/core" "$fixture/next-core"
printf 'OFFLINE replacement rehearsal only. Fixture: %s\n' "$fixture"
for revision in "$old" "$new"; do
  [[ -z $(git -C "$core" ls-tree -r --name-only "$revision" -- .env auth.json) ]]
  git -C "$core" archive --format=tar "$revision" -o "$fixture/$revision.tar"
  sha256sum "$fixture/$revision.tar"
done
tar -xf "$fixture/$old.tar" -C "$fixture/core"
tar -xf "$fixture/$new.tar" -C "$fixture/next-core"
cd "$fixture"
run_phase() {
  printf 'Source phase: %s\n' "$1"
  timeout 120 env -i PATH=/usr/bin:/bin LANG=C.UTF-8 TZ=UTC HOME="$fixture/home" \
    HERMES_HOME="$fixture/custom-state" TMPDIR="$fixture" TMP="$fixture" TEMP="$fixture" \
    HERMES_DISABLE_LAZY_INSTALLS=1 HERMES_ENABLE_PROJECT_PLUGINS=0 STATUS_REPLACEMENT=1 \
    "$python" -I -B "$here/offline.py" "$fixture/core" \
    PluginTests.test_modern_working_and_clear_through_native_loader
  diff -qr --exclude=.git --exclude=__pycache__ "$here/.." "$fixture/custom-state/plugins/hermes-slack-working-status"
}
run_phase "$old" 2>&1 | tee "$fixture/before.log"
mv "$fixture/core" "$fixture/old-core"
mv "$fixture/next-core" "$fixture/core"
run_phase "$new" 2>&1 | tee "$fixture/after.log"
printf 'PASS: same external plugin bytes/home selected before and after actual source-export replacement. No updater or live service executed.\n'
