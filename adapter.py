"""Only the private status transport boundary is overridden; see COMPATIBILITY.md."""
import logging

from plugins.platforms.slack import adapter as builtin

logger = logging.getLogger(__name__)


class WorkingStatusSlackAdapter(builtin.SlackAdapter):
    async def _set_thread_status(self, chat_id: str, team_id: str, thread_ts: str,
                                 status: str, fail_label: str) -> None:
        try:
            client = self._get_client(chat_id, team_id=team_id)
            modern = (getattr(client, "agents_sessions_setStatus", None)
                      if builtin._sdk_supports_agent_sessions() else None)
            if modern is not None:
                try:
                    await modern(channel_id=chat_id, thread_ts=thread_ts,
                                 status="processing" if status else "active")
                    return
                except Exception as exc:
                    if not builtin._slack_error_is(exc, "not_authorized"):
                        raise
            await client.assistant_threads_setStatus(
                channel_id=chat_id, thread_ts=thread_ts, status=status)
        except Exception:
            # Never log response bodies, credentials or message/thread identifiers.
            logger.debug("Slack working-status request %s", fail_label)
