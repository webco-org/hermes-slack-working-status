# Hermes Slack working status

Version **0.1.1** · MIT · external compatibility plugin.

A small external Hermes plugin that keeps the bundled Slack transport and changes
only its thread-status payload boundary. Hermes core stays unmodified.

| Selected API | Working | Clear |
| --- | --- | --- |
| `agents.sessions.setStatus` | `processing` | `active` |
| `assistant.threads.setStatus` | Original configured/dynamic text | Empty string |

Only a structured `not_authorized` response from the modern method permits one
legacy attempt, with the original text. Timeouts, rate limits, network failures,
other error codes and message substrings never trigger plugin retries. Existing
SDK transport retry policy is not changed. Status failures remain best-effort;
no raw Slack error bodies or identifiers are added to plugin logs.

## Important compatibility tradeoff

This is **not a stable public Slack subclass API**. The plugin deliberately imports
`plugins.platforms.slack.adapter` and overrides `_set_thread_status`. Native plugin
validation reports that private import; it is expected and is not suppressed.
`register_platform` is supported, but the inherited implementation is private.
See [COMPATIBILITY.md](COMPATIBILITY.md) for the conservative source/interface gate.

The distinct plugin identity is `hermes-slack-working-status`; the platform remains
`slack`. Never install this as `platforms/slack`: disabling a same-key shadow can
remove Slack entirely rather than restore the built-in.

No extra Python dependencies, tools, approval transports, schedules, updater hooks,
background services, credential stores or global class monkeypatches are added.
Use an existing Hermes environment with Slack support. Do not use raw pip to alter
Hermes's managed runtime. This package does not install dependencies at import.

## Install a reviewed revision

Public repository: `webco-org/hermes-slack-working-status`.
Obtain the **full 40-character plugin commit** from that repository's GitHub
release/install notes, then inspect that exact revision before installing. Release
notes must provide the literal pinned install command after publication; this
source document cannot pin the future commit that contains itself. Do not use a
branch name, a Git tree ID, or either **Hermes core** revision below as the plugin
commit. If no reviewed published commit is available, wait rather than guessing.

The commands below are templates. Replace every angle-bracket placeholder with
your target profile and the published immutable plugin commit. Their syntax is
checked against the tested native CLI parser and current Hermes docs.

```bash
# Download disabled; retain normal consent and dependency/security checks.
hermes -p <TARGET_PROFILE> plugins install webco-org/hermes-slack-working-status \
  --ref <FULL_40_CHARACTER_PLUGIN_COMMIT> --no-enable
hermes -p <TARGET_PROFILE> plugins list

# Operator-authorized activation from an external shell, not a gateway child.
hermes -p <TARGET_PROFILE> plugins enable hermes-slack-working-status
```

Do not add bypass flags or override grants. Review the expected private-import
warning rather than disabling validation. For a local review, extract the source
archive into an ordinary review directory and run the offline suite below; this
does **not** require placing anything in a live profile's plugins directory.

**After enabling, perform an operator-controlled gateway drain/restart using the
supported procedure for your installation, from an external shell.** A gateway
restart was required in the verified installation: enabling/hot reload alone did
not activate the visible status. Never restart a gateway from its own child.

Before activation, identify the target gateway/profile and its supported
drain/restart procedure. A registry change alone does not establish that a running
gateway has retired an old adapter. No service-specific restart command is supplied
for an unknown installation. Verify the selected adapter, one socket owner, working
and clear badge appearance, normal replies, and a safe approved approval-card flow.
Do not introduce a live API diagnostic probe without separate review.

### Verified experience and limits

Working status appearance and cleanup after the reply were confirmed on **one
installation after a supported gateway restart**. This confirms visible behavior,
not which Slack status API handled the request or compatibility with other core
versions. Post-plugin single-socket ownership and a fresh live approval-card flow
were not independently verified; those remain installation-specific checks. The
offline suite below covers their native behavior with synthetic transports.

## Disable / uninstall / rollback

Under an approved maintenance window:

```bash
hermes -p <TARGET_PROFILE> plugins disable hermes-slack-working-status
hermes -p <TARGET_PROFILE> plugins list
# After the native adapter handover/drain:
hermes -p <TARGET_PROFILE> plugins remove hermes-slack-working-status
```

Disable the **unique plugin name**, never `platforms/slack`. Fresh native discovery
then selects the bundled Slack adapter; both disable and directory removal are
tested. Verify actual gateway handover separately. There is no core patch, data
migration or source rollback to apply. A damaged/missing built-in cannot be repaired
by disabling this plugin. Remove the override when an independently verified
upstream release supplies the fix.

## Reproducible offline verification

Prerequisites: Bash/Git/coreutils/timeout/time and an **already provisioned** Hermes
Python environment containing Hermes's runtime and Slack dependencies. The tests
use stdlib `unittest`, not pytest; no downloads or dependency installation occur.
Create/select your own scratch directory outside any live profile state store.

```bash
bash tests/verify-offline.sh <HERMES_CHECKOUT> <EXISTING_PYTHON> <OWNED_SCRATCH> \
  30cd82e62d700a24fded01580e7ce019dca160be
bash tests/verify-offline.sh <HERMES_CHECKOUT> <EXISTING_PYTHON> <OWNED_SCRATCH> \
  53c4361cffaf9964d4f76278e49cf36175dbaf7c
bash tests/verify-offline.sh <HERMES_CHECKOUT> <EXISTING_PYTHON> <OWNED_SCRATCH> \
  a9994c56650480a17dd16d448819010c86a986d9
bash tests/rehearse-update.sh <HERMES_CHECKOUT> <EXISTING_PYTHON> <OWNED_SCRATCH>
```

These commands are the complete **offline integration** lane: each verifier call
without `TEST_SELECTOR` runs all **38 tests**, followed by the separate two-phase
source-replacement rehearsal. Even the mocked payload checks use native plugin
discovery and registration in their fixtures; they are not a standalone pure-unit
suite. There is no separate pure-unit lane in this package. Optional
`TEST_SELECTOR` runs are focused diagnostics, not the complete gate; bare
`unittest discover` is not equivalent because the file is named `offline.py`.

The verifier exports **tracked committed core source**, not uncommitted checkout
changes, into scratch. It does not copy `.env`, tokens, profiles or sessions. It
runs with an empty inherited environment, custom HOME/HERMES_HOME, isolated Python,
no bytecode writes, lazy installs disabled, DNS/socket denial, and an audit guard
against non-scratch writes and child processes. These controls are test containment,
not an OS security sandbox. Invocation fixtures and native output remain in scratch.

Tests exercise real discovery, registration, gateway factory selection, SDK method
wrappers, inherited typing/cleanup, full metadata parity, profile scope, native
approval-card actor/request/double-click guards, config bridge, standalone cron
sender, callback wiring, disable/removal and compatibility refusal/rollback.
Transport responses are synthetic. Socket lifecycle uses a fake SDK transport;
no Slack connection or live approval is made by these tests. The replacement
rehearsal swaps real source exports beneath the same external plugin/home between
processes; it does not run the Hermes updater and proves no future-version guarantee.

Offline results do not establish live Slack behavior; the one-installation visible
acceptance above is separate evidence, not a universal compatibility claim.

Aim for **under five minutes** of total local verification, including setup and
teardown. This is a nonblocking ideal: a slower run calls for measurement and an
optimization follow-up, never an aggregate release/deployment veto or reduced
coverage. Existing per-process timeouts contain hangs; a timed-out or partial run
is not a passing suite. Measure whole commands, not just unittest's reported time.

## Review and automation

`.coderabbit.yaml` requests evidence-driven correctness/security review of PRs,
incremental changes and drafts, with practical SOLID guidance rather than a
framework rewrite. Automatic approvals and code-changing finishing touches are
disabled; it authorizes no automatic fix, merge or deployment. The configuration
alone does not install the GitHub app or prove a review took place.

Hosted CI and an exact-head CodeRabbit review are **not established** by this
package. No CI workflow, paid service, schedule or deployment automation is added.
Maintainers must arrange any required hosted review/checks through their authorized
repository process. Independent release review and official catalog admission
remain separate from these local checks.

## License and references

See [LICENSE](LICENSE) and [NOTICE](NOTICE) for preserved upstream MIT attribution.

- [Hermes platform plugins](https://hermes-agent.nousresearch.com/docs/developer-guide/adding-platform-adapters)
- [Plugin developer guide](https://hermes-agent.nousresearch.com/docs/developer-guide/plugins/)
- [Plugin installation and management](https://hermes-agent.nousresearch.com/docs/user-guide/features/plugins)
