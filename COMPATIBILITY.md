# Compatibility and maintenance policy

## Reviewed source contracts

Version 0.1.1 is tested against real Hermes source exports:

- `30cd82e62d700a24fded01580e7ce019dca160be`
- `53c4361cffaf9964d4f76278e49cf36175dbaf7c`
- `a9994c56650480a17dd16d448819010c86a986d9`

Between `53c4361cffaf` and `a9994c566504`, only two pinned files changed:
`plugins/platforms/slack/adapter.py` (ruff `F402`/`LOG014` lint cleanups;
`_set_thread_status` and the status transport contract are unchanged) and
`hermes_cli/plugins_context.py` (added `cron_agent_scheduling_allowed` and
`webhook_delivery_platforms`). `core-contract.json` records the reviewed SHA-256
entries for each file so previously tested revisions and `a9994c566504` are all
admitted while unreviewed drift still refuses.

These adjacent commits differ in gateway loop handling; the selected Slack,
registration and base-adapter contracts are identical. The replacement rehearsal
is therefore evidence for a real unrelated-source update, **not** evidence that a
changed Slack implementation will work. Linux/Python 3.14.9, slack-sdk 3.45.0,
slack-bolt 1.30.0 and aiohttp 3.14.5 were exercised; other platforms and dependency
combinations require their own checks.

The native `requires_hermes: ">=0.23.6"` manifest field is only advisory here:
many main commits share that base version, and unknown versions may be accepted
by the loader. Admission is instead decided before platform replacement by:

1. SHA-256 equality of all files listed in `core-contract.json` (Slack adapter and
   declarative metadata siblings, base adapter, platform registry, plugin context,
   loader and ledger). Missing source, including source-less distributions, or
   differing bytes cause refusal. This deliberately rejects harmless edits too.
2. Actual coroutine/parameter contracts for the overridden method and both callers,
   plus callable signature binding for client selection and structured error/SDK
   detection helpers.
3. A local collector invoking the pinned bundled `register` declaration. Exactly
   one valid `slack` `PlatformEntry` must be declared with the original factory and
   without `trusted_inbound`. Nothing is registered during this collection.
4. The complete collected metadata is passed to the native tracked registrar,
   changing only `adapter_factory`. Native ownership changes `plugin_name` to this
   unique plugin; authorization/config/cron/display/dependency/routing fields are
   preserved. An existing unrelated concrete Slack override is not displaced.

The implementation imports no private Slack adapter until the source gate passes.
No credential lookup, client construction, dependency installation or socket open
is part of the plugin gate. Native registration remains profile-scoped and tracked.
On a registrar exception after a registry write, native compare-and-swap restores
only this candidate's entry to its prior concrete/deferred registration. A later
writer is not removed. Compatibility/import/metadata exceptions warn and leave the
existing entry/deferred loader alone. Enabled status in `plugins list` is not proof
of selection: a refused plugin can remain enabled but inactive. Review its warning
and disable it until a reviewed compatible release is available.

A core with a missing Slack file cannot itself import a working built-in. The
plugin preserves the deferred built-in registration; it does not repair damaged
core. Missing-file tests establish that preservation, restore only their disposable
fixture, and then materialize the built-in. Changed-but-importable contract tests
also prove immediate built-in fallback. No universal recovery promise is made.

## Eager loading and private imports

On the tested loader, bundled platform plugins are deferred while enabled external
plugins are eagerly registered. Once compatible, this plugin eagerly imports the
bundled Slack implementation (and available SDKs), but creates **no adapter/app or
socket** until the gateway asks for an adapter. It inherits the single transport
constructor, connection ownership, callback binding and teardown unchanged.

The native scanner warning `adapter.py:4 plugins.platforms.slack.adapter` is an
accepted consequence of ordinary subclassing, not a stable API endorsement. The
core-rebind scanner finds no global monkeypatch. Do not silence native security,
capability, dependency or approval checks to install it.

## Boundaries

- Hashes are conservative compatibility pins, not signatures or proof of trust.
- Only listed contracts are pinned, not every transitive Hermes/SDK dependency.
  Unrelated source changes can be admitted; that is not automatic certification.
- This does not detect malicious in-memory rebinding or hot source races. Run
  normal reviewed updates with process handover, not source edits under a live
  process. Private API compatibility remains a maintenance responsibility.
- No status retry is added except one modern-to-legacy `not_authorized` fallback.
  Existing SDK transport retry behavior is unchanged; a failed legacy call ends
  that attempt and the inherited lifecycle handles its normal tracking cleanup.
- Existing ignored-channel, ambiguous-workspace, reply/thread and approval behavior
  is inherited, including upstream limitations. This is not a transport fork.
- Working status appearance and cleanup were confirmed on one installation after
  a supported gateway restart; enabling/hot reload alone did not activate that
  experience. This does not identify the responding Slack API or establish
  post-plugin single-socket ownership or a fresh live approval-card test. Use an
  operator-controlled restart/handover from an external shell, never a gateway
  child; see [README.md](README.md).
- No universal future compatibility, official catalog acceptance, hosted CI or
  exact-head CodeRabbit review is claimed. Local offline integration results and
  the scoped visible acceptance are distinct evidence.

## Updating the plugin

If core contracts change, let the plugin refuse and leave bundled Slack selected.
Review the actual upstream delta, determine whether the override is still needed,
add regressions for changed interfaces/metadata, and run the full focused suite plus
replacement rehearsal against the new exact core revision. Only then publish a new
reviewed plugin version/pin. Never blindly regenerate hashes to turn a refusal green.
Keep original failing evidence and require an independent reviewer. Do not add an
auto-reapply updater or modify Hermes source to keep the plugin working.
