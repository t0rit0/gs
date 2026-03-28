"""Unit tests for checkpointer_factory module.

Tests the factory routing, path resolution, caching, fallback, and lifecycle.
All database interactions are mocked — no real SQLite connections.
"""
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from langgraph.checkpoint.memory import MemorySaver

# ============================================
# Fixtures
# ============================================

@pytest.fixture
def mock_config():
    """Create a mock ConfigManager."""
    config = MagicMock()
    config.get.side_effect = lambda key, default=None: {
        "langgraph.checkpoint.type": "memory",
        "langgraph.checkpoint.connection_string": "",
    }.get(key, default)
    return config


@pytest.fixture
def sqlite_config():
    """Create a mock ConfigManager configured for sqlite."""
    config = MagicMock()
    config.get.side_effect = lambda key, default=None: {
        "langgraph.checkpoint.type": "sqlite",
        "langgraph.checkpoint.connection_string": "/tmp/test_checkpoints.db",
    }.get(key, default)
    return config


@pytest.fixture
def sqlite_default_path_config():
    """Config with sqlite type but no connection_string."""
    config = MagicMock()
    config.get.side_effect = lambda key, default=None: {
        "langgraph.checkpoint.type": "sqlite",
        "langgraph.checkpoint.connection_string": "",
    }.get(key, default)
    return config


@pytest.fixture(autouse=True)
def reset_sqlite_state():
    """Reset module-level sqlite state before each test."""
    import backend.services.checkpointer_factory as factory
    original_conn = factory._sqlite_conn
    original_saver = factory._sqlite_saver
    factory._sqlite_conn = None
    factory._sqlite_saver = None
    yield
    factory._sqlite_conn = original_conn
    factory._sqlite_saver = original_saver


def _setup_sqlite_mocks():
    """Create and return mock objects for sqlite checkpointer tests."""
    mock_conn = AsyncMock()
    mock_saver_instance = MagicMock()
    mock_saver_instance.setup = AsyncMock()
    mock_aiosqlite = MagicMock()
    mock_aiosqlite.connect = AsyncMock(return_value=mock_conn)
    mock_saver_cls = MagicMock(return_value=mock_saver_instance)
    return mock_conn, mock_aiosqlite, mock_saver_cls, mock_saver_instance


# ============================================
# Tests: get_async_checkpointer
# ============================================

class TestGetAsyncCheckpointer:
    """Tests for the async checkpointer factory function."""

    @pytest.mark.asyncio
    async def test_returns_memory_saver_for_memory_type(self, mock_config):
        """Memory type should return a MemorySaver instance."""
        from backend.services.checkpointer_factory import get_async_checkpointer

        result = await get_async_checkpointer(mock_config)
        assert isinstance(result, MemorySaver)

    @pytest.mark.asyncio
    async def test_returns_memory_saver_for_unknown_type(self, mock_config):
        """Unknown type should fall back to MemorySaver."""
        from backend.services.checkpointer_factory import get_async_checkpointer

        mock_config.get.side_effect = lambda key, default=None: {
            "langgraph.checkpoint.type": "unknown_type",
        }.get(key, default)

        result = await get_async_checkpointer(mock_config)
        assert isinstance(result, MemorySaver)

    @pytest.mark.asyncio
    async def test_creates_sqlite_saver_for_sqlite_type(self, sqlite_config):
        """Sqlite type should create AsyncSqliteSaver with correct path."""
        from backend.services.checkpointer_factory import get_async_checkpointer

        mock_conn, mock_aiosqlite, mock_saver_cls, mock_saver_instance = (
            _setup_sqlite_mocks()
        )

        with (
            patch("backend.services.checkpointer_factory.SQLITE_AVAILABLE", True),
            patch("backend.services.checkpointer_factory.aiosqlite", mock_aiosqlite),
            patch(
                "backend.services.checkpointer_factory.AsyncSqliteSaver", mock_saver_cls
            ),
        ):
            result = await get_async_checkpointer(sqlite_config)

        mock_aiosqlite.connect.assert_awaited_once_with("/tmp/test_checkpoints.db")
        mock_saver_cls.assert_called_once_with(mock_conn)
        mock_saver_instance.setup.assert_awaited_once()
        assert result is mock_saver_instance

    @pytest.mark.asyncio
    async def test_uses_default_path_when_no_connection_string(
        self, sqlite_default_path_config
    ):
        """Should use data/checkpoints.db when no connection_string configured."""
        from backend.services.checkpointer_factory import get_async_checkpointer

        mock_conn, mock_aiosqlite, mock_saver_cls, mock_saver_instance = (
            _setup_sqlite_mocks()
        )
        mock_db_dir = MagicMock()
        mock_db_dir.__truediv__ = MagicMock(return_value="data/checkpoints.db")

        with (
            patch("backend.services.checkpointer_factory.SQLITE_AVAILABLE", True),
            patch("backend.services.checkpointer_factory.aiosqlite", mock_aiosqlite),
            patch(
                "backend.services.checkpointer_factory.AsyncSqliteSaver", mock_saver_cls
            ),
            patch("backend.database.base.DB_DIR", mock_db_dir),
        ):
            await get_async_checkpointer(sqlite_default_path_config)

        called_path = mock_aiosqlite.connect.call_args[0][0]
        assert "checkpoints.db" in called_path

    @pytest.mark.asyncio
    async def test_caches_singleton_instance(self, sqlite_config):
        """Should return the same instance on subsequent calls."""
        from backend.services.checkpointer_factory import get_async_checkpointer

        mock_conn, mock_aiosqlite, mock_saver_cls, mock_saver_instance = (
            _setup_sqlite_mocks()
        )

        with (
            patch("backend.services.checkpointer_factory.SQLITE_AVAILABLE", True),
            patch("backend.services.checkpointer_factory.aiosqlite", mock_aiosqlite),
            patch(
                "backend.services.checkpointer_factory.AsyncSqliteSaver", mock_saver_cls
            ),
        ):
            result1 = await get_async_checkpointer(sqlite_config)
            result2 = await get_async_checkpointer(sqlite_config)

        assert result1 is result2
        mock_aiosqlite.connect.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_falls_back_to_memory_when_unavailable(self, sqlite_config):
        """Should fall back to MemorySaver when sqlite package unavailable."""
        from backend.services.checkpointer_factory import get_async_checkpointer

        with patch("backend.services.checkpointer_factory.SQLITE_AVAILABLE", False):
            result = await get_async_checkpointer(sqlite_config)
        assert isinstance(result, MemorySaver)


# ============================================
# Tests: close_checkpointer
# ============================================

class TestCloseCheckpointer:
    """Tests for the checkpointer cleanup function."""

    @pytest.mark.asyncio
    async def test_close_checkpointer_closes_sqlite_connection(self, sqlite_config):
        """Should close the aiosqlite connection."""
        import backend.services.checkpointer_factory as factory
        from backend.services.checkpointer_factory import (
            close_checkpointer,
            get_async_checkpointer,
        )

        mock_conn, mock_aiosqlite, mock_saver_cls, mock_saver_instance = (
            _setup_sqlite_mocks()
        )

        with (
            patch("backend.services.checkpointer_factory.SQLITE_AVAILABLE", True),
            patch("backend.services.checkpointer_factory.aiosqlite", mock_aiosqlite),
            patch(
                "backend.services.checkpointer_factory.AsyncSqliteSaver", mock_saver_cls
            ),
        ):
            await get_async_checkpointer(sqlite_config)
            await close_checkpointer()

        mock_conn.close.assert_awaited_once()
        assert factory._sqlite_conn is None
        assert factory._sqlite_saver is None

    @pytest.mark.asyncio
    async def test_close_checkpointer_is_idempotent(self):
        """Calling close when no connection exists should not raise."""
        from backend.services.checkpointer_factory import close_checkpointer

        await close_checkpointer()
        await close_checkpointer()


# ============================================
# Tests: get_checkpointer (sync, backward compat)
# ============================================

class TestGetCheckpointerSync:
    """Tests for the synchronous get_checkpointer function (backward compat)."""

    def test_returns_memory_saver_for_memory_type(self, mock_config):
        """Memory type should return MemorySaver via sync path."""
        from backend.services.checkpointer_factory import get_checkpointer

        result = get_checkpointer(mock_config)
        assert isinstance(result, MemorySaver)

    def test_returns_memory_saver_for_unknown_type(self, mock_config):
        """Unknown type should return MemorySaver via sync path."""
        from backend.services.checkpointer_factory import get_checkpointer

        mock_config.get.side_effect = lambda key, default=None: {
            "langgraph.checkpoint.type": "redis",
        }.get(key, default)

        result = get_checkpointer(mock_config)
        assert isinstance(result, MemorySaver)
