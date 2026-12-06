"""Native loader/adapter tests. All service responses are synthetic; no live Slack."""
import json
import os
from pathlib import Path
import shutil
import socket
import sys
import tempfile
import unittest
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, call, patch

PACKAGE = Path(__file__).resolve().parents[1]
CORE = Path(sys.argv.pop(1)).resolve(strict=True)
SCRATCH = Path(os.environ["TMPDIR"]).resolve(strict=True)
if not sys.flags.isolated or not sys.dont_write_bytecode:
    raise SystemExit("Use -I -B")
for key in ("HOME", "HERMES_HOME"):
    home = Path(os.environ[key]).resolve(strict=True)
    if not home.is_relative_to(SCRATCH) or home == SCRATCH:
        raise SystemExit("Disposable custom home required")
if Path(os.environ["HERMES_HOME"]) == Path(os.environ["HOME"]) / ".hermes":
    raise SystemExit("Do not use the platform-default state shape")
if not CORE.is_relative_to(SCRATCH) or os.environ.get("HERMES_DISABLE_LAZY_INSTALLS") != "1":
    raise SystemExit("Exported scratch source and disabled lazy installs required")
sys.path.insert(0, str(CORE))


class OfflineViolation(BaseException):
    pass


NETWORK_ATTEMPTS = []


def deny_network(*args, **kwargs):
    NETWORK_ATTEMPTS.append(True)
    raise OfflineViolation("Network forbidden")


GUARDS = []
for target, name in (
    (socket.socket, "connect"), (socket.socket, "connect_ex"),
    (socket.socket, "sendto"), (socket.socket, "sendmsg"),
    (socket, "create_connection"), (socket, "getaddrinfo"),
    (socket, "gethostbyname"), (socket, "gethostbyname_ex"),
):
    guard = patch.object(target, name, deny_network)
    guard.start()
    GUARDS.append(guard)


def audit(event, args):
    if event == "open":
        filename, mode, flags = args
        if isinstance(filename, (str, bytes, os.PathLike)):
            path = Path(os.fsdecode(filename)).resolve()
            writing = flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND)
            if writing and path != Path(os.devnull) and not path.is_relative_to(SCRATCH):
                raise OfflineViolation("Write outside scratch forbidden")
            if path.name in {".env", "auth.json"} and not path.is_relative_to(SCRATCH):
                raise OfflineViolation("Live secret read forbidden")
    elif event in {"subprocess.Popen", "os.system", "os.exec", "os.posix_spawn"}:
        raise OfflineViolation("Child processes forbidden in offline tests")


sys.addaudithook(audit)
from hermes_constants import set_hermes_home_override, reset_hermes_home_override
from hermes_cli.plugins import PluginManager, get_plugin_manager
from gateway.platform_registry import platform_registry
from gateway.config import Platform, PlatformConfig
from slack_sdk.errors import SlackApiError

NAME = "hermes-slack-working-status"


class ColdAdmissionTests(unittest.TestCase):
    def test_incompatible_cold_load_does_not_import_private_adapter(self):
        self.assertNotIn("plugins.platforms.slack.adapter", sys.modules)
        with tempfile.TemporaryDirectory(prefix="cold-case-", dir=SCRATCH) as temp:
            home = Path(temp) / "custom-state"
            shutil.copytree(PACKAGE, home / "plugins" / NAME, ignore=shutil.ignore_patterns(".git", "__pycache__"))
            (home / "config.yaml").write_text(json.dumps({"plugins": {"enabled": [NAME]}}))
            scope = set_hermes_home_override(home)
            manager = get_plugin_manager()
            target = CORE / "plugins/platforms/slack/adapter_hint.py"
            before = target.read_bytes()
            try:
                target.write_bytes(before + b"\n# synthetic cold-start contract drift\n")
                with self.assertLogs(level="WARNING") as logs:
                    manager.discover_and_load()
                self.assertTrue(any("Slack working-status inactive" in line for line in logs.output))
                self.assertNotIn("plugins.platforms.slack.adapter", sys.modules)
                entry, deferred = platform_registry.snapshot_registration(
                    "slack", scope=platform_registry.current_scope_key())
                self.assertIsNone(entry)
                self.assertIsNotNone(deferred)
                target.write_bytes(before)
                entry = platform_registry.get("slack")
                assert entry is not None
                self.assertEqual(getattr(entry.adapter_factory, "__name__"), "SlackAdapter")
            finally:
                target.write_bytes(before)
                manager.unload()
                reset_hermes_home_override(scope)
        self.assertEqual(NETWORK_ATTEMPTS, [])


class PluginTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        global slack
        from plugins.platforms.slack import adapter as slack
        self.temp = tempfile.TemporaryDirectory(prefix="case-", dir=SCRATCH)
        self.home = (Path(os.environ["HERMES_HOME"]) if os.environ.get("STATUS_REPLACEMENT") == "1"
                     else Path(self.temp.name) / "custom-state")
        self.home.mkdir(exist_ok=True)
        self.scope = set_hermes_home_override(self.home)
        self.manager = get_plugin_manager()
        self.plugin_path = self.home / "plugins" / NAME
        if (PACKAGE / "plugin.yaml").exists() and os.environ.get("STATUS_BASELINE") != "1":
            if not self.plugin_path.exists():
                shutil.copytree(PACKAGE, self.plugin_path, ignore=shutil.ignore_patterns(".git", "__pycache__"))
        self.configure(enabled=[NAME])
        with patch.object(slack, "AsyncApp") as app, patch.object(slack, "AsyncSocketModeHandler") as socket_handler:
            self.manager.discover_and_load()
            app.assert_not_called()
            socket_handler.assert_not_called()
        self.client = SimpleNamespace(agents_sessions_setStatus=AsyncMock(), assistant_threads_setStatus=AsyncMock())
        self.config = PlatformConfig(enabled=True, typing_indicator=True, typing_status_text="is working")
        self.adapter: Any = platform_registry.create_adapter("slack", self.config)
        self.assertIsNotNone(self.adapter)
        self.adapter._app = SimpleNamespace(client=self.client)
        self.metadata = {"thread_id": "123.456", "team_id": "T_TEST"}
        supported = patch.object(slack, "_AGENT_SESSIONS_SUPPORTED", True)
        supported.start()
        self.addCleanup(supported.stop)

    def tearDown(self):
        self.manager.unload()
        reset_hermes_home_override(self.scope)
        self.temp.cleanup()
        self.assertEqual(NETWORK_ATTEMPTS, [])

    def configure(self, enabled=(), disabled=()):
        (self.home / "config.yaml").write_text(json.dumps({"plugins": {"enabled": list(enabled), "disabled": list(disabled)}}))

    def expected(self, *statuses):
        return [call(channel_id="C_TEST", thread_ts="123.456", status=s) for s in statuses]

    async def cycle(self):
        await self.adapter.send_typing("C_TEST", self.metadata)
        self.assertTrue(self.adapter._active_status_threads)
        await self.adapter.stop_typing("C_TEST", self.metadata)
        self.assertFalse(self.adapter._active_status_threads)

    async def test_modern_working_and_clear_through_native_loader(self):
        await self.cycle()
        self.assertEqual(self.client.agents_sessions_setStatus.await_args_list, self.expected("processing", "active"))
        self.client.assistant_threads_setStatus.assert_not_awaited()
        self.assertEqual(type(self.adapter).__name__, "WorkingStatusSlackAdapter")

    async def test_not_authorized_falls_back_once(self):
        self.client.agents_sessions_setStatus.side_effect = SlackApiError(
            "synthetic", {"ok": False, "error": "not_authorized"})
        await self.cycle()
        self.assertEqual(self.client.agents_sessions_setStatus.await_args_list, self.expected("processing", "active"))
        self.assertEqual(self.client.assistant_threads_setStatus.await_args_list, self.expected("is working", ""))

    def assert_builtin(self):
        entry: Any = platform_registry.get("slack")
        self.assertIsNotNone(entry)
        self.assertEqual(entry.adapter_factory.__name__, "SlackAdapter")
        self.assertNotEqual(entry.plugin_name, NAME)
        return entry

    def test_changed_source_contract_leaves_builtin(self):
        target = CORE / "plugins/platforms/slack/adapter_hint.py"
        before = target.read_bytes()
        try:
            target.write_bytes(before + b"\n# synthetic drift, only in disposable export\n")
            self.manager.discover_and_load(force=True)
            self.assert_builtin()
        finally:
            target.write_bytes(before)

    async def test_legacy_sdk_preserves_text_and_empty_clear(self):
        with patch.object(slack, "_AGENT_SESSIONS_SUPPORTED", False):
            await self.cycle()
        self.assertEqual(self.client.assistant_threads_setStatus.await_args_list, self.expected("is working", ""))
        self.client.agents_sessions_setStatus.assert_not_awaited()

    async def test_legacy_only_client_is_not_given_enums(self):
        del self.client.agents_sessions_setStatus
        await self.cycle()
        self.assertEqual(self.client.assistant_threads_setStatus.await_args_list, self.expected("is working", ""))

    async def test_dynamic_text_on_legacy_and_fallback(self):
        self.adapter._status_text = {"C_TEST": "is inspecting a file"}
        for fallback in (False, True):
            with self.subTest(fallback=fallback):
                self.client.assistant_threads_setStatus.reset_mock()
                self.client.agents_sessions_setStatus.side_effect = SlackApiError("synthetic", {"error": "not_authorized"})
                with patch.object(slack, "_AGENT_SESSIONS_SUPPORTED", fallback):
                    await self.cycle()
                self.assertEqual(self.client.assistant_threads_setStatus.await_args_list, self.expected("is inspecting a file", ""))

    async def test_other_errors_never_fall_back_or_retry(self):
        errors: list[Exception] = [SlackApiError("not_authorized in message only", {"error": code}) for code in (
            "invalid_arguments", "invalid_status", "missing_scope", "invalid_auth", "ratelimited",
            "access_denied", "channel_not_found", "not_authed", "token_revoked", "service_unavailable")]
        errors += [TimeoutError("not_authorized"), ConnectionError("not_authorized"), RuntimeError("not_authorized")]
        for error in errors:
            with self.subTest(kind=type(error).__name__, code=getattr(error, "response", None)):
                self.client.agents_sessions_setStatus.reset_mock()
                self.client.agents_sessions_setStatus.side_effect = error
                await self.cycle()
                self.assertEqual(self.client.agents_sessions_setStatus.await_args_list, self.expected("processing", "active"))
                self.client.assistant_threads_setStatus.assert_not_awaited()

    async def test_failed_fallback_is_bounded_and_cleans_tracking(self):
        error = SlackApiError("synthetic", {"error": "not_authorized"})
        self.client.agents_sessions_setStatus.side_effect = error
        self.client.assistant_threads_setStatus.side_effect = error
        await self.cycle()
        self.assertEqual(self.client.agents_sessions_setStatus.await_args_list, self.expected("processing", "active"))
        self.assertEqual(self.client.assistant_threads_setStatus.await_args_list, self.expected("is working", ""))

    async def test_legacy_failure_is_not_retried(self):
        self.client.assistant_threads_setStatus.side_effect = TimeoutError("synthetic")
        with patch.object(slack, "_AGENT_SESSIONS_SUPPORTED", False):
            await self.cycle()
        self.assertEqual(self.client.assistant_threads_setStatus.await_args_list, self.expected("is working", ""))
        self.client.agents_sessions_setStatus.assert_not_awaited()

    async def test_untracked_explicit_clear(self):
        for supported in (True, False):
            with self.subTest(modern=supported), patch.object(slack, "_AGENT_SESSIONS_SUPPORTED", supported):
                await self.adapter.stop_typing("C_TEST", self.metadata)
        self.assertEqual(self.client.agents_sessions_setStatus.await_args_list, self.expected("active"))
        self.assertEqual(self.client.assistant_threads_setStatus.await_args_list, self.expected(""))
        self.assertFalse(self.adapter._active_status_threads)

    async def test_untracked_clear_can_fall_back_once(self):
        self.client.agents_sessions_setStatus.side_effect = SlackApiError("synthetic", {"error": "not_authorized"})
        await self.adapter.stop_typing("C_TEST", self.metadata)
        self.assertEqual(self.client.agents_sessions_setStatus.await_args_list, self.expected("active"))
        self.assertEqual(self.client.assistant_threads_setStatus.await_args_list, self.expected(""))

    async def test_cleanup_without_metadata_uses_unique_tracked_thread(self):
        await self.adapter.send_typing("C_TEST", self.metadata)
        await self.adapter.stop_typing("C_TEST")
        self.assertEqual(self.client.agents_sessions_setStatus.await_args_list, self.expected("processing", "active"))
        self.assertFalse(self.adapter._active_status_threads)

    async def test_no_thread_and_disconnected_adapter_do_not_send(self):
        await self.adapter.send_typing("C_TEST")
        await self.adapter.stop_typing("C_TEST")
        self.adapter._app = None
        await self.adapter.send_typing("C_TEST", self.metadata)
        await self.adapter.stop_typing("C_TEST", self.metadata)
        self.client.agents_sessions_setStatus.assert_not_awaited()
        self.client.assistant_threads_setStatus.assert_not_awaited()

    async def test_ambiguous_workspace_clear_keeps_both_threads(self):
        await self.adapter.send_typing("C_TEST", self.metadata)
        await self.adapter.send_typing("C_TEST", {**self.metadata, "team_id": "T_OTHER"})
        tracked = dict(self.adapter._active_status_threads)
        self.client.agents_sessions_setStatus.reset_mock()
        await self.adapter.stop_typing("C_TEST", {"thread_id": "123.456"})
        self.assertEqual(self.adapter._active_status_threads, tracked)
        self.client.agents_sessions_setStatus.assert_not_awaited()
        await self.adapter.stop_typing("C_TEST", self.metadata)
        self.assertEqual(set(self.adapter._active_status_threads), {("T_OTHER", "C_TEST", "123.456")})
        self.assertEqual(self.client.agents_sessions_setStatus.await_args_list, self.expected("active"))

    async def test_workspace_client_selection_is_inherited(self):
        other = SimpleNamespace(agents_sessions_setStatus=AsyncMock(), assistant_threads_setStatus=AsyncMock())
        self.adapter._team_clients["T_TEST"] = other
        await self.cycle()
        self.assertEqual(other.agents_sessions_setStatus.await_args_list, self.expected("processing", "active"))
        self.client.agents_sessions_setStatus.assert_not_awaited()

    async def test_real_sdk_wrappers_and_structured_error(self):
        from slack_sdk.web.async_client import AsyncWebClient
        from slack_sdk.web.async_slack_response import AsyncSlackResponse
        client = AsyncWebClient(token="synthetic-offline", retry_handlers=[])
        client.api_call = AsyncMock(return_value={"ok": True})
        self.adapter._app.client = client
        await self.cycle()
        self.assertEqual([c.args[0] for c in client.api_call.await_args_list], ["agents.sessions.setStatus"] * 2)
        self.assertEqual([c.kwargs["json"]["status"] for c in client.api_call.await_args_list], ["processing", "active"])
        response = AsyncSlackResponse(client=client, http_verb="POST", api_url="https://slack.invalid/api/status",
                                     req_args={}, data={"ok": False, "error": "not_authorized"}, headers={}, status_code=200)
        client.api_call.reset_mock()
        client.api_call.side_effect = [SlackApiError("synthetic", response), {"ok": True}] * 2
        await self.cycle()
        self.assertEqual([c.args[0] for c in client.api_call.await_args_list],
                         ["agents.sessions.setStatus", "assistant.threads.setStatus"] * 2)
        self.assertEqual([c.kwargs["json"]["status"] for c in client.api_call.await_args_list],
                         ["processing", "is working", "active", ""])

    def test_gateway_factory_constructs_one_adapter_and_no_socket(self):
        from gateway.run_adapters import GatewayAdapterLifecycleMixin
        runner: Any = object.__new__(GatewayAdapterLifecycleMixin)
        runner.config = SimpleNamespace(group_sessions_per_user=False, thread_sessions_per_user=False)
        cls = type(self.adapter)
        original = cls.__init__
        count = []
        def counted(instance, config):
            count.append(instance)
            original(instance, config)
        with patch.object(cls, "__init__", counted), patch.object(slack, "AsyncApp") as app, patch.object(slack, "AsyncSocketModeHandler") as socket_handler:
            selected: Any = runner._create_adapter(Platform("slack"), self.config)
            self.assertIsInstance(selected, cls)
            self.assertIs(selected.config, self.config)
            self.assertIs(selected.gateway_runner, runner)
            self.assertEqual(len(count), 1)
            self.assertIsNone(selected._app)
            self.assertIsNone(selected._handler)
            app.assert_not_called()
            socket_handler.assert_not_called()
        self.assertEqual(len([e for e in platform_registry.loaded_entries() if e.name == "slack"]), 1)

    def test_all_metadata_matches_native_bundled_registration(self):
        from dataclasses import fields, is_dataclass
        import inspect

        def comparable(value):
            # Native discovery imports each bundled plugin under a profile-specific
            # module name. Compare actual function code/defaults/closure, not addresses.
            if inspect.isfunction(value):
                return (inspect.getsourcefile(value), value.__qualname__, value.__code__,
                        comparable(value.__defaults__), comparable(value.__kwdefaults__),
                        tuple(comparable(c.cell_contents) for c in value.__closure__ or ()))
            if is_dataclass(value):
                return {f.name: comparable(getattr(value, f.name)) for f in fields(value)}
            if isinstance(value, dict):
                return {k: comparable(v) for k, v in value.items()}
            if isinstance(value, (tuple, list)):
                return [comparable(v) for v in value]
            return value

        selected: Any = platform_registry.get("slack")
        self.configure(disabled=[NAME])
        self.manager.discover_and_load(force=True)
        original = self.assert_builtin()
        for field in fields(original):
            if field.name not in {"adapter_factory", "plugin_name"}:
                with self.subTest(field=field.name):
                    self.assertEqual(comparable(getattr(selected, field.name)), comparable(getattr(original, field.name)))
        self.assertEqual(selected.plugin_name, NAME)
        self.assertFalse(selected.trusted_inbound)
        self.assertTrue(selected.credential_exclusive)
        self.assertEqual(selected.cron_deliver_env_var, "SLACK_HOME_CHANNEL")
        self.assertEqual(selected.allowed_users_env, "SLACK_ALLOWED_USERS")
        self.assertIs(selected.standalone_sender_fn, slack._standalone_send)
        self.assertEqual(selected.target_ref_syntax_fn("C12345678:123.456"), ("C12345678", "123.456"))

    def test_only_status_method_is_overridden(self):
        cls = type(self.adapter)
        self.assertEqual(cls.__bases__, (slack.SlackAdapter,))
        self.assertEqual({k for k in cls.__dict__ if not k.startswith("__") and k != "_abc_impl"}, {"_set_thread_status"})
        for name in dir(slack.SlackAdapter):
            if name in {"_set_thread_status", "_abc_impl"} or name.startswith("__"):
                continue
            original = getattr(slack.SlackAdapter, name)
            selected = getattr(cls, name)
            self.assertIs(getattr(selected, "__func__", selected), getattr(original, "__func__", original), name)

    def test_repeat_discovery_disable_and_removal(self):
        selected = platform_registry.get("slack")
        self.manager.discover_and_load()
        self.assertIs(platform_registry.get("slack"), selected)
        self.manager.discover_and_load(force=True)
        self.assertEqual(getattr(self.selected().adapter_factory, "__name__"), "WorkingStatusSlackAdapter")
        self.configure(disabled=[NAME])
        self.manager.discover_and_load(force=True)
        self.assert_builtin()
        self.configure(enabled=[NAME])
        self.manager.discover_and_load(force=True)
        self.assertEqual(getattr(self.selected().adapter_factory, "__name__"), "WorkingStatusSlackAdapter")
        self.plugin_path.rename(self.home / "removed-plugin")
        self.manager.discover_and_load(force=True)
        self.assert_builtin()

    def test_other_profile_keeps_builtin(self):
        selected = platform_registry.get("slack")
        other = self.home.parent / "second-custom-state"
        other.mkdir()
        (other / "config.yaml").write_text('{"plugins":{"enabled":[],"disabled":[]}}')
        scope = set_hermes_home_override(other)
        manager = PluginManager()
        try:
            manager.discover_and_load()
            self.assert_builtin()
        finally:
            manager.unload()
            reset_hermes_home_override(scope)
        self.assertIs(platform_registry.get("slack"), selected)

    def test_each_missing_or_changed_pinned_file_refuses_before_replace(self):
        contract = json.loads((PACKAGE / "core-contract.json").read_text())
        for relative in contract["sha256"]:
            target = CORE / relative
            before = target.read_bytes()
            for missing in (False, True):
                with self.subTest(path=relative, missing=missing):
                    try:
                        if missing:
                            target.unlink()
                        else:
                            target.write_bytes(before + b"\n# synthetic drift\n")
                        self.manager.discover_and_load(force=True)
                        if missing:
                            # Cannot make a damaged built-in importable. Prove its
                            # deferred registration survived, then restore test source
                            # before materializing it (never repair real core).
                            entry, deferred = platform_registry.snapshot_registration(
                                "slack", scope=platform_registry.current_scope_key())
                            self.assertIsNone(entry)
                            self.assertIsNotNone(deferred)
                        else:
                            self.assert_builtin()
                    finally:
                        target.write_bytes(before)
                    self.assert_builtin()

    def test_missing_and_drifted_live_interfaces_keep_builtin(self):
        for name, value in (("_set_thread_status", None), ("send_typing", lambda self: None),
                            ("_get_client", None)):
            with self.subTest(name=name):
                with patch.object(slack.SlackAdapter, name, value):
                    self.manager.discover_and_load(force=True)
                self.assert_builtin()

    def test_metadata_exception_and_unexpected_shape_keep_builtin(self):
        for replacement in (lambda ctx: None, lambda ctx: (_ for _ in ()).throw(RuntimeError("synthetic"))):
            with patch.object(slack, "register", replacement):
                self.manager.discover_and_load(force=True)
            self.assert_builtin()

    def test_private_import_failure_keeps_builtin(self):
        import builtins
        original = builtins.__import__
        def broken(name, globals=None, locals=None, fromlist=(), level=0):
            if "WorkingStatusSlackAdapter" in (fromlist or ()):
                raise ImportError("synthetic private-import failure")
            return original(name, globals, locals, fromlist, level)
        with patch.object(builtins, "__import__", broken):
            self.manager.discover_and_load(force=True)
        self.assert_builtin()

    def test_registrar_failure_after_registry_write_restores_builtin(self):
        original = platform_registry.register
        def broken(entry, **kwargs):
            original(entry, **kwargs)
            if entry.plugin_name == NAME:
                raise RuntimeError("synthetic exception before ledger attachment")
        with patch.object(platform_registry, "register", broken):
            self.manager.discover_and_load(force=True)
        self.assert_builtin()
        self.manager.discover_and_load(force=True)
        self.assertEqual(getattr(self.selected().adapter_factory, "__name__"), "WorkingStatusSlackAdapter")

    def test_registrar_refusal_and_post_ledger_exception_keep_builtin(self):
        from hermes_cli.plugins import PluginContext
        original = PluginContext.register_platform
        for failure in ("refuse", "after-ledger"):
            with self.subTest(failure=failure):
                def broken(ctx, *args, **kwargs):
                    if ctx.manifest.name != NAME:
                        return original(ctx, *args, **kwargs)
                    if failure == "refuse":
                        return None
                    original(ctx, *args, **kwargs)
                    raise RuntimeError("synthetic post-ledger exception")
                with patch.object(PluginContext, "register_platform", broken):
                    self.manager.discover_and_load(force=True)
                self.assert_builtin()
                self.manager.discover_and_load(force=True)
                self.assertEqual(getattr(self.selected().adapter_factory, "__name__"), "WorkingStatusSlackAdapter")

    def test_unrelated_override_is_not_displaced(self):
        other = self.home / "plugins" / "a-slack-override"
        other.mkdir()
        (other / "plugin.yaml").write_text('name: a-slack-override\nkind: platform\nversion: 0.0.0\n')
        (other / "__init__.py").write_text(
            'def register(ctx):\n'
            '    ctx.register_platform(name="slack", label="Other", adapter_factory=lambda cfg: None, check_fn=lambda: True)\n')
        self.configure(enabled=["a-slack-override", NAME])
        self.manager.discover_and_load(force=True)
        self.assertEqual(self.selected().plugin_name, "a-slack-override")

    def test_invalid_bundled_metadata_refuses_without_replacement(self):
        original = slack.register
        for mode in ("duplicate", "identity", "trusted", "unknown-field"):
            with self.subTest(mode=mode):
                def changed(ctx):
                    class Capture:
                        def register_platform(self, **kwargs):
                            self.kwargs = kwargs
                    capture = Capture()
                    original(capture)
                    if mode == "duplicate":
                        ctx.register_platform(**capture.kwargs)
                    elif mode == "identity":
                        capture.kwargs["name"] = "other"
                    elif mode == "trusted":
                        capture.kwargs["trusted_inbound"] = True
                    else:
                        capture.kwargs["unreviewed_field"] = True
                    ctx.register_platform(**capture.kwargs)
                with patch.object(slack, "register", changed):
                    self.manager.discover_and_load(force=True)
                self.assert_builtin()

    def test_native_validation_keeps_private_import_warning_no_core_rebinding(self):
        from hermes_cli.plugin_validate_private_imports import private_import_findings
        from hermes_cli.plugin_validate_core_override import core_override_findings
        findings = private_import_findings(PACKAGE)
        self.assertTrue(any("plugins.platforms.slack" in f for f in findings), findings)
        self.assertEqual(core_override_findings(PACKAGE), [])
        print("Accepted private-import diagnostic:", findings)

    def selected(self) -> Any:
        entry = platform_registry.get("slack")
        self.assertIsNotNone(entry)
        return entry

    async def test_approval_handler_preserves_actor_request_and_double_click_guards(self):
        from approval import gate
        from approval.gateway_wait import _ApprovalEntry
        session = "offline:slack:approval"
        entry = _ApprovalEntry({"request_id": "offline-request", "command": "synthetic action"})
        entry.authority = {"requester_id": "U_OWNER", "approvers": [], "chat_type": "group"}
        entry.card_deny_only = False
        self.client.chat_update = AsyncMock()
        self.client.chat_postEphemeral = AsyncMock()
        self.adapter.set_authorization_check(lambda user, chat_type, chat_id: user in {"U_OWNER", "U_PEER"})
        marker = ("T_TEST", "77.1")
        self.adapter._approval_resolved[marker] = False
        self.adapter._approval_request_ids[marker] = "offline-request"
        body = {"team": {"id": "T_TEST"}, "channel": {"id": "C_TEST"},
                "user": {"id": "U_PEER", "name": "Peer"}, "message": {"ts": "77.1", "blocks": []}}
        action = {"action_id": "hermes_approve_once", "value": session}
        gate._gateway_queues[session] = [entry]
        try:
            ack = AsyncMock()
            await self.adapter._handle_approval_action(ack, body, action)
            ack.assert_awaited_once()
            self.assertIsNone(entry.result)
            self.assertFalse(entry.event.is_set())
            self.assertIn(marker, self.adapter._approval_resolved)
            self.client.chat_postEphemeral.assert_awaited_once()
            body["user"]["id"] = "U_OWNER"
            await self.adapter._handle_approval_action(AsyncMock(), body, action)
            self.assertEqual(entry.result, "once")
            self.assertTrue(entry.event.is_set())
            self.assertFalse(gate.has_blocking_approval(session))
            self.assertNotIn(marker, self.adapter._approval_request_ids)
            self.client.chat_update.assert_awaited_once()
            await self.adapter._handle_approval_action(AsyncMock(), body, action)
            self.client.chat_update.assert_awaited_once()
        finally:
            gate._gateway_queues.pop(session, None)

    async def test_unauthorized_approval_click_is_acked_without_resolving(self):
        self.adapter.set_authorization_check(lambda *args: False)
        self.adapter._approval_resolved["77.1"] = False
        ack = AsyncMock()
        with patch("approval.gate.resolve_gateway_approval_card") as resolve:
            await self.adapter._handle_approval_action(ack, {
                "channel": {"id": "C_TEST"}, "user": {"id": "U_DENIED"},
                "message": {"ts": "77.1", "blocks": []}},
                {"action_id": "hermes_approve_once", "value": "offline-session"})
        ack.assert_awaited_once()
        resolve.assert_not_called()
        self.assertFalse(self.adapter._approval_resolved["77.1"])

    def test_scoped_auth_and_config_bridge_do_not_leak_process_settings(self):
        from agent.secret_scope import set_secret_scope, reset_secret_scope, set_multiplex_context, reset_multiplex_context
        entry: Any = platform_registry.get("slack")
        with patch.dict(os.environ, {"SLACK_ALLOWED_USERS": "U_PROCESS", "SLACK_REQUIRE_MENTION": "true"}):
            multiplex = set_multiplex_context(True)
            scope = set_secret_scope({"SLACK_ALLOWED_USERS": "U_SCOPED"})
            try:
                self.assertTrue(self.adapter._is_interactive_user_authorized("U_SCOPED", channel_id="C_TEST"))
                self.assertFalse(self.adapter._is_interactive_user_authorized("U_PROCESS", channel_id="C_TEST"))
                extra = entry.apply_yaml_config_fn({}, {"require_mention": False})
                self.assertEqual(extra["require_mention"], False)
                self.assertEqual(os.environ["SLACK_REQUIRE_MENTION"], "true")
            finally:
                reset_secret_scope(scope)
                reset_multiplex_context(multiplex)

    async def test_cron_standalone_sender_and_thread_payload_are_preserved(self):
        import aiohttp
        from unittest.mock import MagicMock
        entry: Any = platform_registry.get("slack")
        session = MagicMock()
        session.__aenter__ = AsyncMock(return_value=session)
        session.__aexit__ = AsyncMock(return_value=False)
        with patch.object(aiohttp, "ClientSession", return_value=session), patch.object(
                slack, "_slack_json_post", new=AsyncMock(return_value={"ok": True, "ts": "88.1"})) as post:
            result = await entry.standalone_sender_fn(PlatformConfig(token="synthetic-offline"),
                                                      "C_TEST", "Offline notification", thread_id="123.456")
        self.assertTrue(result["success"])
        self.assertEqual(result["message_id"], "88.1")
        self.assertEqual(post.await_count, 1)
        assert post.await_args is not None
        self.assertEqual(post.await_args.args[2], "chat.postMessage")
        self.assertEqual(post.await_args.args[3]["thread_ts"], "123.456")
        self.assertEqual(post.await_args.args[3]["channel"], "C_TEST")

    def test_bolt_registration_keeps_all_approval_callbacks(self):
        from unittest.mock import MagicMock
        app = MagicMock()
        self.adapter._app = app
        self.adapter._register_bolt_handlers()
        for action_id in self.adapter._APPROVAL_CHOICES:
            self.assertIn(call(action_id), app.action.call_args_list)
        for action_id in self.adapter._CONFIRM_CHOICES:
            self.assertIn(call(action_id), app.action.call_args_list)
        registered = [c.args[0] for c in app.action.return_value.call_args_list]
        self.assertIn(self.adapter._handle_approval_action, registered)
        self.assertIn(self.adapter._handle_slash_confirm_action, registered)

    async def test_inherited_socket_start_stop_and_disconnect_with_fake_transport(self):
        import asyncio
        started = asyncio.Event()
        closed = AsyncMock()
        async def run():
            started.set()
            await asyncio.Event().wait()
        fake = SimpleNamespace(client=SimpleNamespace(), start_async=run, close_async=closed)
        self.adapter._app_token = "synthetic-offline"
        self.client.close = AsyncMock()
        with patch.object(slack, "AsyncSocketModeHandler", return_value=fake) as construct:
            self.adapter._start_socket_mode_handler()
            await asyncio.wait_for(started.wait(), 1)
            task = self.adapter._socket_mode_task
            construct.assert_called_once()
            await self.adapter.stop_inbound()
            self.assertTrue(task.done())
            self.assertIsNone(self.adapter._handler)
            closed.assert_awaited_once()
            await self.adapter.disconnect()
            self.client.close.assert_awaited_once()
            self.assertIsNone(self.adapter._app)
            closed.assert_awaited_once()

    def test_native_cli_command_templates_parse(self):
        import argparse
        import contextlib
        import io
        from hermes_cli.subcommands.plugins import build_plugins_parser
        parser = argparse.ArgumentParser()
        build_plugins_parser(parser.add_subparsers(dest="command"), cmd_plugins=lambda args: None)
        for command in ("install", "enable", "disable", "remove", "validate"):
            with self.subTest(command=command), contextlib.redirect_stdout(io.StringIO()) as output:
                with self.assertRaises(SystemExit) as result:
                    parser.parse_args(["plugins", command, "--help"])
                self.assertEqual(result.exception.code, 0)
                self.assertIn(command, output.getvalue())
        parsed = parser.parse_args(["plugins", "install", "OWNER/hermes-slack-working-status", "--ref", "a" * 40, "--no-enable"])
        self.assertTrue(parsed.no_enable)


if __name__ == "__main__":
    unittest.main(verbosity=2)
