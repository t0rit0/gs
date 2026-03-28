"""
MessageHistoryService - Unified message history reading

Read message history from LangGraph checkpointer (MainAgent path)
with fallback to messages table (DrHyper legacy path).
"""

import logging

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from backend.database.base import SessionLocal
from backend.database.crud import message_crud

logger = logging.getLogger(__name__)


class MessageHistoryService:
    """
    Unified message history reading service.

    Priority:
    1. LangGraph checkpointer (MainAgent path)
    2. messages table (DrHyper legacy fallback)
    """

    def __init__(self):
        self._agent = None

    def _get_agent(self):
        """Lazily obtain MainAgent singleton reference."""
        if self._agent is None:
            from backend.api.server import _main_agent_instance
            self._agent = _main_agent_instance
        return self._agent

    def set_agent(self, agent):
        """Set MainAgent reference directly (called from server.py startup)."""
        self._agent = agent

    async def get_messages(self, conversation_id: str) -> list[dict]:
        """
        Get message history for a conversation.

        Args:
            conversation_id: Conversation identifier

        Returns:
            List of message dicts with role, content, timestamp, has_images
        """
        # Try checkpointer first (MainAgent path)
        messages = await self._get_from_checkpointer(conversation_id)
        if messages is not None:
            return messages

        # Fallback to messages table (DrHyper path)
        return self._get_from_db(conversation_id)

    async def get_message_count(self, conversation_id: str) -> int:
        """
        Get message count for a conversation.

        Args:
            conversation_id: Conversation identifier

        Returns:
            Number of messages
        """
        messages = await self.get_messages(conversation_id)
        return len(messages)

    async def _get_from_checkpointer(self, conversation_id: str) -> list[dict] | None:
        """
        Read messages from LangGraph checkpointer.

        Returns None if not available (so fallback can be used).
        """
        agent = self._get_agent()
        if agent is None or agent.checkpointer is None:
            return None

        try:
            config = {"configurable": {"thread_id": conversation_id}}
            checkpoint = await agent.checkpointer.aget(config)

            if not checkpoint:
                return None

            values = checkpoint.get("channel_values", checkpoint)
            lc_messages = values.get("messages", [])

            if not lc_messages:
                return None

            result = []
            for msg in lc_messages:
                formatted = self._format_lc_message(msg)
                if formatted:
                    result.append(formatted)

            return result

        except Exception as e:
            logger.warning(f"Failed to read from checkpointer: {e}")
            return None

    def _get_from_db(self, conversation_id: str) -> list[dict]:
        """Read messages from messages table (DrHyper legacy fallback)."""
        try:
            with SessionLocal() as db:
                messages = message_crud.list_by_conversation(db, conversation_id)
                return [
                    {
                        "role": msg.role,
                        "content": msg.content,
                        "timestamp": msg.timestamp.isoformat() if msg.timestamp else None,
                        "has_images": bool(msg.image_paths),
                    }
                    for msg in messages
                ]
        except Exception as e:
            logger.warning(f"Failed to read from messages table: {e}")
            return []

    def _format_lc_message(self, msg) -> dict | None:
        """
        Convert LangChain message to frontend-compatible format.

        Maps:
        - HumanMessage -> "human"
        - AIMessage -> "ai"
        - SystemMessage -> "system"
        """
        if isinstance(msg, HumanMessage):
            role = "human"
        elif isinstance(msg, AIMessage):
            role = "ai"
        elif isinstance(msg, SystemMessage):
            role = "system"
        else:
            # Skip unknown message types (e.g., ToolMessage) - internal, not for display
            return None

        # Skip empty messages
        content = msg.content
        if not content or (isinstance(content, str) and not content.strip()):
            return None

        # Extract timestamp from message metadata if available
        timestamp = None
        if hasattr(msg, "additional_kwargs"):
            ts = msg.additional_kwargs.get("timestamp")
            if ts:
                timestamp = ts.isoformat() if hasattr(ts, "isoformat") else str(ts)

        return {
            "role": role,
            "content": content,
            "timestamp": timestamp,
        }


# Singleton
message_history_service = MessageHistoryService()
