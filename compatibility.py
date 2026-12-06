"""Conservative admission gate; no credentials, installs, clients or sockets."""
import hashlib
import inspect
import json
from pathlib import Path


class IncompatibleCore(Exception):
    """Only static, nonsecret reasons belong in this exception."""


def check_source_contract():
    from gateway import platform_registry as registry_module

    root = Path(registry_module.__file__).resolve().parent.parent
    contract = json.loads(Path(__file__).with_name("core-contract.json").read_text())
    for relative, expected in contract["sha256"].items():
        path = root / relative
        allowed = (expected,) if isinstance(expected, str) else tuple(expected)
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() not in allowed:
            raise IncompatibleCore("unreviewed or missing core contract: " + relative)
    return root


def check_interfaces(builtin, ctx):
    cls = builtin.SlackAdapter
    for name, parameters in (
        ("_set_thread_status", ("self", "chat_id", "team_id", "thread_ts", "status", "fail_label")),
        ("send_typing", ("self", "chat_id", "metadata")),
        ("stop_typing", ("self", "chat_id", "metadata")),
    ):
        method = getattr(cls, name, None)
        if not inspect.iscoroutinefunction(method) or tuple(inspect.signature(method).parameters) != parameters:
            raise IncompatibleCore("missing or changed Slack interface: " + name)
    inspect.signature(cls._get_client).bind(None, "channel", team_id="team")
    inspect.signature(builtin._slack_error_is).bind(Exception(), "not_authorized")
    inspect.signature(builtin._sdk_supports_agent_sessions).bind()
    if not callable(ctx.register_platform):
        raise IncompatibleCore("register_platform unavailable")


def capture_metadata(builtin):
    """Run the pinned declarative register against a collector, never a real registry."""
    from gateway.platform_registry import PlatformEntry

    class Capture:
        def __init__(self):
            self.entries = []

        def register_platform(self, **kwargs):
            self.entries.append(kwargs)

    capture = Capture()
    builtin.register(capture)
    if len(capture.entries) != 1:
        raise IncompatibleCore("bundled registration must declare exactly one platform")
    metadata = dict(capture.entries[0])
    entry = PlatformEntry(**metadata)  # Validate the full shape before replacing anything.
    if entry.name != "slack" or entry.adapter_factory is not builtin.SlackAdapter or entry.trusted_inbound:
        raise IncompatibleCore("unexpected Slack identity or authorization metadata")
    return metadata
