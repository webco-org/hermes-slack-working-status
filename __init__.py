"""External Slack working-status plugin. No transport starts at registration."""
import logging

logger = logging.getLogger(__name__)


def register(ctx):
    from .compatibility import IncompatibleCore, capture_metadata, check_interfaces, check_source_contract

    # All imports/interface checks/metadata preparation finish BEFORE replacement.
    try:
        root = check_source_contract()
        from .adapter import WorkingStatusSlackAdapter, builtin
        check_interfaces(builtin, ctx)
        metadata = capture_metadata(builtin)
        metadata["adapter_factory"] = WorkingStatusSlackAdapter
        from gateway.platform_registry import platform_registry
        scope = platform_registry.current_scope_key()
        previous = platform_registry.snapshot_registration("slack", scope=scope)
        if previous[0] is not None:
            import inspect
            from pathlib import Path
            factory = previous[0].adapter_factory
            if (getattr(factory, "__name__", "") != "SlackAdapter"
                    or Path(inspect.getfile(factory)).resolve() != root / "plugins/platforms/slack/adapter.py"):
                raise IncompatibleCore("another Slack override is already selected")
    except Exception as exc:
        reason = str(exc) if isinstance(exc, IncompatibleCore) else "compatibility check failed"
        logger.warning("Slack working-status inactive (%s); existing Slack registration retained. "
                       "Disable hermes-slack-working-status or use a reviewed compatible release.", reason)
        return

    try:
        handle = ctx.register_platform(**metadata)
        if handle is None:
            raise RuntimeError("platform registration refused")
    except Exception:
        # Native CAS only restores OUR displaced entry, never a subsequent writer.
        # Covers a registrar failing after mutation but before ledger attachment.
        current = platform_registry.snapshot_registration("slack", scope=scope)
        if current[0] is not None and current[0].adapter_factory is WorkingStatusSlackAdapter:
            platform_registry.restore_registration("slack", current, previous, scope=scope)
        raise RuntimeError("Slack working-status registration failed; previous registration retained") from None
