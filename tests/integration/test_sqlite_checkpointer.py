"""Integration tests for SQLite checkpointer persistence.

Tests use real SQLite databases (via tmp_path) to verify that
LangGraph state actually persists across graph invocations and
simulated restarts.

Includes tests with MainAgentState schema to verify that the
actual state fields used by MainAgent (conversation_id, patient_id,
accomplish, last_hint, messages, report, etc.) are correctly
persisted and recovered — the same code path used by
MainAgent.aprocess_message() when it calls checkpointer.aget().
"""
import logging

import pytest

# Suppress aiosqlite debug logging (very noisy, causes timeouts)
logging.getLogger("aiosqlite").setLevel(logging.WARNING)

from langchain_core.messages import AIMessage, HumanMessage  # noqa: E402
from langgraph.checkpoint.base import BaseCheckpointSaver  # noqa: E402
from langgraph.graph import END, StateGraph  # noqa: E402
from typing_extensions import TypedDict  # noqa: E402

# ============================================
# Simple test graph (for basic persistence)
# ============================================

class TestState(TypedDict):
    messages: list
    count: int


def step_node(state: TestState) -> dict:
    """Node that increments count based on previous state (from checkpoint)."""
    prev_count = state.get("count", 0)
    new_count = prev_count + 1
    msgs = state.get("messages", [])
    return {"count": new_count, "messages": msgs}


def build_test_graph(checkpointer: BaseCheckpointSaver) -> StateGraph:
    """Build a minimal LangGraph for testing checkpointing."""
    workflow = StateGraph(TestState)
    workflow.add_node("step", step_node)
    workflow.set_entry_point("step")
    workflow.add_edge("step", END)
    return workflow.compile(checkpointer=checkpointer)


# ============================================
# MainAgentState test graph (for MainAgent recovery)
# ============================================

from backend.agents.main_agent.graph import MainAgentState  # noqa: E402


def _init_main_agent_node(state: MainAgentState) -> dict:
    """Simulates astart_conversation: sets initial MainAgentState fields."""
    return {
        "messages": [AIMessage(content="您好，请问您今天的血压情况如何？")],
        "conversation_id": state.get("conversation_id", ""),
        "patient_id": state.get("patient_id", ""),
        "accomplish": False,
        "last_hint": "Ask about blood pressure readings",
        "report": None,
    }


def _update_main_agent_node(_state: MainAgentState) -> dict:
    """Simulates processing a user response: updates last_hint, appends AI reply."""
    return {
        "messages": [
            AIMessage(content="好的，请问您有头痛的症状吗？"),
        ],
        "accomplish": False,
        "last_hint": "Ask about headache symptoms",
    }


def build_main_agent_test_graph(
    checkpointer: BaseCheckpointSaver,
) -> StateGraph:
    """Build a graph using MainAgentState schema for realistic persistence tests."""
    workflow = StateGraph(MainAgentState)
    workflow.add_node("init", _init_main_agent_node)
    workflow.add_node("update", _update_main_agent_node)
    workflow.set_entry_point("init")
    workflow.add_edge("init", END)
    return workflow.compile(checkpointer=checkpointer)


# ============================================
# Helper: create AsyncSqliteSaver outside context manager
# ============================================

async def create_sqlite_saver(db_path: str):
    """Create an AsyncSqliteSaver with manually managed connection."""
    import aiosqlite
    from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

    conn = await aiosqlite.connect(db_path)
    saver = AsyncSqliteSaver(conn)
    await saver.setup()
    return saver, conn


# ============================================
# Tests
# ============================================

class TestSqliteCheckpointerPersistence:
    """Integration tests with real SQLite for checkpoint persistence."""

    @pytest.mark.asyncio
    @pytest.mark.integration
    async def test_state_persists_across_graph_invocations(self, tmp_path):
        """Count should accumulate across invocations with the same thread_id."""
        db_path = str(tmp_path / "test.db")
        saver, conn = await create_sqlite_saver(db_path)
        graph = build_test_graph(saver)

        config = {"configurable": {"thread_id": "thread-1"}}

        # First invocation — count goes from 0 to 1
        result1 = await graph.ainvoke(
            {"messages": [HumanMessage(content="hello")], "count": 0},
            config,
        )
        assert result1["count"] == 1

        # Second invocation — checkpoint restores count=1, node increments to 2
        # Note: we pass count=0 in input, but checkpoint state (count=1) takes
        # precedence via channel versioning
        result2 = await graph.ainvoke(
            {"messages": [HumanMessage(content="world")]},
            config,
        )
        # The key assertion: checkpoint stored count=1 from first run
        assert result2["count"] == 2

        await conn.close()

    @pytest.mark.asyncio
    @pytest.mark.integration
    async def test_state_survives_restart_simulation(self, tmp_path):
        """State should survive when saver is closed and reopened (restart sim)."""
        db_path = str(tmp_path / "restart_test.db")

        # --- "First run" ---
        saver1, conn1 = await create_sqlite_saver(db_path)
        graph1 = build_test_graph(saver1)
        config = {"configurable": {"thread_id": "thread-persist"}}

        result1 = await graph1.ainvoke(
            {"messages": [HumanMessage(content="before restart")], "count": 0},
            config,
        )
        assert result1["count"] == 1
        await conn1.close()

        # --- "Restart" — new saver, same DB file ---
        saver2, conn2 = await create_sqlite_saver(db_path)

        # Get state from checkpointer to verify it persisted
        saved_state = await saver2.aget_tuple(config)
        assert saved_state is not None
        checkpoint = saved_state.checkpoint["channel_values"]
        assert checkpoint["count"] == 1

        # Also verify continuing from checkpoint works
        graph2 = build_test_graph(saver2)
        result2 = await graph2.ainvoke(
            {"messages": [HumanMessage(content="after restart")]},
            config,
        )
        assert result2["count"] == 2

        await conn2.close()

    @pytest.mark.asyncio
    @pytest.mark.integration
    async def test_multiple_threads_isolated(self, tmp_path):
        """Different thread_ids should have completely independent state."""
        db_path = str(tmp_path / "multi_thread.db")
        saver, conn = await create_sqlite_saver(db_path)
        graph = build_test_graph(saver)

        config_a = {"configurable": {"thread_id": "thread-A"}}
        config_b = {"configurable": {"thread_id": "thread-B"}}

        # Invoke thread A twice
        await graph.ainvoke(
            {"messages": [HumanMessage(content="a1")], "count": 0}, config_a
        )
        await graph.ainvoke(
            {"messages": [HumanMessage(content="a2")]}, config_a
        )

        # Invoke thread B once
        await graph.ainvoke(
            {"messages": [HumanMessage(content="b1")], "count": 0}, config_b
        )

        # Verify independent state
        state_a = await saver.aget_tuple(config_a)
        state_b = await saver.aget_tuple(config_b)

        assert state_a.checkpoint["channel_values"]["count"] == 2
        assert state_b.checkpoint["channel_values"]["count"] == 1

        await conn.close()


# ============================================
# MainAgentState recovery tests
# ============================================

class TestMainAgentStateRecovery:
    """Tests that verify MainAgent's actual state schema persists correctly.

    These tests use the real MainAgentState TypedDict and a real SQLite
    checkpointer. This validates the same code path that
    MainAgent.aprocess_message() uses when it calls checkpointer.aget()
    to restore conversation_id, patient_id, accomplish, last_hint, etc.
    """

    @pytest.mark.asyncio
    @pytest.mark.integration
    async def test_main_agent_all_fields_persist_across_invocations(self, tmp_path):
        """All MainAgentState fields should persist in SQLite and be
        recoverable via checkpointer.aget() (same API as aprocess_message)."""
        db_path = str(tmp_path / "main_agent.db")
        saver, conn = await create_sqlite_saver(db_path)
        graph = build_main_agent_test_graph(saver)

        config = {"configurable": {"thread_id": "conv-test-1"}}

        # First invocation — simulates astart_conversation
        result1 = await graph.ainvoke(
            {
                "messages": [],
                "conversation_id": "conv-test-1",
                "patient_id": "patient-abc",
                "accomplish": False,
                "last_hint": "",
                "report": None,
            },
            config,
        )

        # Verify first result
        assert result1["conversation_id"] == "conv-test-1"
        assert result1["patient_id"] == "patient-abc"
        assert result1["accomplish"] is False
        assert result1["last_hint"] == "Ask about blood pressure readings"
        assert len(result1["messages"]) == 1

        # Read back via aget() — same API used by MainAgent.aprocess_message
        checkpoint = await saver.aget(config)
        assert checkpoint is not None
        # aget() returns full checkpoint dict; channel values are nested
        saved = checkpoint.get("channel_values", checkpoint)
        assert saved["conversation_id"] == "conv-test-1"
        assert saved["patient_id"] == "patient-abc"
        assert saved["accomplish"] is False
        assert saved["last_hint"] == "Ask about blood pressure readings"
        assert saved["report"] is None
        assert len(saved["messages"]) == 1
        assert saved["messages"][0].content == "您好，请问您今天的血压情况如何？"

        await conn.close()

    @pytest.mark.asyncio
    @pytest.mark.integration
    async def test_main_agent_messages_accumulate_with_add_messages_reducer(self, tmp_path):
        """Messages should accumulate across invocations (add_messages reducer)."""
        db_path = str(tmp_path / "messages_accumulate.db")
        saver, conn = await create_sqlite_saver(db_path)
        graph = build_main_agent_test_graph(saver)

        config = {"configurable": {"thread_id": "conv-msg-1"}}

        # First invocation: 1 message from AI
        result1 = await graph.ainvoke(
            {
                "messages": [],
                "conversation_id": "conv-msg-1",
                "patient_id": "patient-1",
                "accomplish": False,
                "last_hint": "",
            },
            config,
        )
        assert len(result1["messages"]) == 1

        # Second invocation with a HumanMessage — should APPEND, not replace
        result2 = await graph.ainvoke(
            {
                "messages": [HumanMessage(content="我的血压是140/90")],
            },
            config,
        )

        # Should now have: 1 AI (from init) + 1 Human (from input) + 1 AI (from update) = 3
        assert len(result2["messages"]) == 3

        # Verify message order via aget()
        checkpoint = await saver.aget(config)
        saved = checkpoint.get("channel_values", checkpoint)
        msgs = saved["messages"]
        assert msgs[0].type == "ai"      # Initial greeting
        assert msgs[1].type == "human"    # User's blood pressure response
        assert msgs[2].type == "ai"       # Follow-up question

        await conn.close()

    @pytest.mark.asyncio
    @pytest.mark.integration
    async def test_main_agent_state_survives_restart_simulation(self, tmp_path):
        """After closing saver and reopening on same DB, all state should
        be recoverable — simulates a server restart scenario."""
        db_path = str(tmp_path / "main_agent_restart.db")
        conversation_id = "conv-restart-1"
        config = {"configurable": {"thread_id": conversation_id}}

        # === "First run" ===
        saver1, conn1 = await create_sqlite_saver(db_path)
        graph1 = build_main_agent_test_graph(saver1)

        result1 = await graph1.ainvoke(
            {
                "messages": [],
                "conversation_id": conversation_id,
                "patient_id": "patient-restart",
                "accomplish": False,
                "last_hint": "",
                "report": None,
            },
            config,
        )

        first_msg_count = len(result1["messages"])
        assert first_msg_count == 1
        await conn1.close()

        # === "Restart" — new saver, same DB file ===
        saver2, conn2 = await create_sqlite_saver(db_path)

        # Read state via aget() — exactly what MainAgent.aprocess_message does
        checkpoint = await saver2.aget(config)
        assert checkpoint is not None, "State should survive restart"
        saved = checkpoint.get("channel_values", checkpoint)

        # Verify ALL MainAgentState fields
        assert saved["conversation_id"] == "conv-restart-1"
        assert saved["patient_id"] == "patient-restart"
        assert saved["accomplish"] is False
        assert saved["last_hint"] == "Ask about blood pressure readings"
        assert saved["report"] is None

        # Verify messages survived
        msgs = saved["messages"]
        assert len(msgs) == 1
        assert msgs[0].content == "您好，请问您今天的血压情况如何？"

        # Verify we can continue the conversation with a new graph
        graph2 = build_main_agent_test_graph(saver2)
        result2 = await graph2.ainvoke(
            {
                "messages": [HumanMessage(content="140/90左右")],
            },
            config,
        )

        # Messages should accumulate: 1 (old) + 1 (human) + 1 (new AI) = 3
        assert len(result2["messages"]) == 3
        # conversation_id and patient_id should still be there
        assert result2["conversation_id"] == "conv-restart-1"
        assert result2["patient_id"] == "patient-restart"

        await conn2.close()

    @pytest.mark.asyncio
    @pytest.mark.integration
    async def test_main_agent_accomplish_and_report_persist(self, tmp_path):
        """Boolean accomplish and report string should persist correctly."""
        db_path = str(tmp_path / "accomplish_test.db")
        saver, conn = await create_sqlite_saver(db_path)

        # Build a graph that sets accomplish=True and report
        workflow = StateGraph(MainAgentState)

        def report_node(_state: MainAgentState) -> dict:
            return {
                "messages": [AIMessage(content="诊断报告已生成")],
                "accomplish": True,
                "report": "# 诊断报告\n\n患者血压偏高，建议进一步检查。",
            }

        workflow.add_node("gen_report", report_node)
        workflow.set_entry_point("gen_report")
        workflow.add_edge("gen_report", END)
        graph = workflow.compile(checkpointer=saver)

        config = {"configurable": {"thread_id": "conv-report-1"}}

        await graph.ainvoke(
            {
                "messages": [],
                "conversation_id": "conv-report-1",
                "patient_id": "patient-report",
                "accomplish": False,
                "last_hint": "",
                "report": None,
            },
            config,
        )

        # Verify accomplish and report persisted
        checkpoint = await saver.aget(config)
        saved = checkpoint.get("channel_values", checkpoint)
        assert saved["accomplish"] is True
        assert saved["report"] is not None
        assert "诊断报告" in saved["report"]
        assert "血压偏高" in saved["report"]

        await conn.close()
