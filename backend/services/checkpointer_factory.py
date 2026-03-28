"""
Checkpointer Factory for LangGraph

Creates LangGraph checkpointers based on configuration.
Supports SQLite (recommended), PostgreSQL (production), and Memory (testing).
"""

import logging

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import MemorySaver

# Try to import PostgresSaver, fall back gracefully if not available
try:
    from langgraph.checkpoint.postgres import PostgresSaver
    POSTGRES_AVAILABLE = True
except ImportError:
    POSTGRES_AVAILABLE = False
    PostgresSaver = None

# Try to import AsyncSqliteSaver, fall back gracefully if not available
try:
    from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
    SQLITE_AVAILABLE = True
except ImportError:
    SQLITE_AVAILABLE = False
    AsyncSqliteSaver = None

import aiosqlite

from backend.config.config_manager import ConfigManager, get_config

logger = logging.getLogger(__name__)

# Module-level state for SQLite connection lifecycle
_sqlite_conn: aiosqlite.Connection | None = None
_sqlite_saver: AsyncSqliteSaver | None = None


def get_checkpointer(config: ConfigManager | None = None) -> BaseCheckpointSaver:
    """
    Create checkpointer based on configuration (synchronous).

    For 'sqlite' type, prefer get_async_checkpointer() which properly
    manages the async connection lifecycle. This sync fallback returns
    MemorySaver if called for sqlite type.

    Args:
        config: Optional ConfigManager instance. If None, uses singleton.

    Returns:
        PostgresSaver or MemorySaver instance
    """
    config = config or get_config()
    checkpoint_type = config.get("langgraph.checkpoint.type", "memory")

    if checkpoint_type == "postgres":
        return _create_postgres_checkpointer(config)
    else:
        logger.info("Creating Memory checkpointer (for testing/dev)")
        return MemorySaver()


async def get_async_checkpointer(
    config: ConfigManager | None = None,
) -> BaseCheckpointSaver:
    """
    Create async checkpointer based on configuration.

    For 'sqlite' type, manages the aiosqlite connection lifecycle.
    The connection is cached as a module-level singleton and reused
    across calls. Call close_checkpointer() on shutdown.

    Args:
        config: Optional ConfigManager instance. If None, uses singleton.

    Returns:
        AsyncSqliteSaver, PostgresSaver, or MemorySaver instance
    """
    global _sqlite_saver, _sqlite_conn

    config = config or get_config()
    checkpoint_type = config.get("langgraph.checkpoint.type", "memory")

    if checkpoint_type == "sqlite":
        if not SQLITE_AVAILABLE:
            logger.warning(
                "SQLite checkpointer requested but langgraph-checkpoint-sqlite "
                "not available. Falling back to Memory checkpointer. "
                "Install with: uv add langgraph-checkpoint-sqlite"
            )
            return MemorySaver()

        # Return cached instance if already initialized
        if _sqlite_saver is not None:
            return _sqlite_saver

        # Determine SQLite path
        conn_string = config.get("langgraph.checkpoint.connection_string", "")
        if not conn_string:
            from backend.database.base import DB_DIR
            conn_string = str(DB_DIR / "checkpoints.db")

        logger.info(f"Creating AsyncSqliteSaver with path: {conn_string}")
        _sqlite_conn = await aiosqlite.connect(conn_string)
        _sqlite_saver = AsyncSqliteSaver(_sqlite_conn)
        await _sqlite_saver.setup()
        logger.info("AsyncSqliteSaver initialized successfully")
        return _sqlite_saver

    elif checkpoint_type == "postgres":
        return _create_postgres_checkpointer(config)

    else:
        logger.info("Creating Memory checkpointer (for testing/dev)")
        return MemorySaver()


async def close_checkpointer() -> None:
    """
    Close the SQLite checkpointer connection.

    Call this on application shutdown to properly release resources.
    Safe to call multiple times (idempotent).
    """
    global _sqlite_saver, _sqlite_conn

    if _sqlite_conn is not None:
        await _sqlite_conn.close()
        _sqlite_conn = None
        _sqlite_saver = None
        logger.info("SQLite checkpointer connection closed")


def _create_postgres_checkpointer(
    config: ConfigManager,
) -> BaseCheckpointSaver:
    """Create a PostgreSQL checkpointer from configuration."""
    if not POSTGRES_AVAILABLE:
        logger.warning(
            "PostgreSQL checkpointer requested but psycopg not available. "
            "Falling back to Memory checkpointer. "
            "Install with: uv add 'psycopg[binary]'"
        )
        return MemorySaver()

    connection_string = config.get("langgraph.checkpoint.connection_string")

    if not connection_string:
        import os
        connection_string = os.getenv("DATABASE_URL")

    if not connection_string:
        logger.warning(
            "PostgreSQL connection string not found. "
            "Falling back to Memory checkpointer. "
            "Set langgraph.checkpoint.connection_string in config.yaml "
            "or DATABASE_URL environment variable."
        )
        return MemorySaver()

    logger.info("Creating PostgreSQL checkpointer")
    checkpointer = PostgresSaver.from_conn_string(connection_string)
    return checkpointer


async def initialize_checkpoint_tables(
    config: ConfigManager | None = None,
) -> None:
    """
    Initialize checkpoint tables if needed.

    For PostgreSQL, creates checkpoint tables.
    For SQLite, tables are created by setup() in get_async_checkpointer().
    For Memory, no initialization needed.
    """
    config = config or get_config()
    checkpoint_type = config.get("langgraph.checkpoint.type", "memory")

    if checkpoint_type == "postgres" and POSTGRES_AVAILABLE:
        checkpointer = get_checkpointer(config)
        if isinstance(checkpointer, PostgresSaver):
            await checkpointer.setup()
            logger.info("PostgreSQL checkpoint tables initialized")
    else:
        logger.info("Skipping checkpoint table initialization (type=%s)", checkpoint_type)


def get_checkpointer_sync(config: ConfigManager | None = None) -> BaseCheckpointSaver:
    """Backward-compatible sync wrapper for get_checkpointer."""
    return get_checkpointer(config)
