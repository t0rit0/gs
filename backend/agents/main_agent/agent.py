"""
MainAgent - LangGraph-based diagnostic agent

Replaces IntentRouter + DrHyper's ConversationLLM.
Uses LangGraph StateGraph with checkpointer for multi-user state management.
"""

import logging
import re
from typing import Optional, Dict, Any, Tuple
import uuid
import time
import asyncio

from langgraph.graph import StateGraph, END
from langchain_openai import ChatOpenAI
from langchain_core.messages import HumanMessage, AIMessage, SystemMessage

from backend.agents.main_agent.graph import MainAgentState
from backend.agents.main_agent import tools
from backend.config.config_manager import get_config
from backend.services.checkpointer_factory import get_checkpointer
from drhyper.utils.logging import get_logger, conversation_context, log_event

logger = get_logger("MainAgent")


class MainAgent:
    """
    Main Diagnostic Agent using LangGraph

    Orchestrates diagnostic conversations through:
    - EntityGraph for diagnostic reasoning
    - Tools for data collection and report generation
    - Checkpointer for automatic state persistence
    """

    # Intent analysis prompt for LLM-based classification
    INTENT_ANALYSIS_PROMPT = """Analyze the user's latest message and determine the intent.

Choose one of the following intents:
- "database_query": User is asking about their medical data (history, medications, allergies, etc.)
  Examples: "What medications am I taking?", "Show me my blood pressure records"
- "diagnostic_question": User is providing health information (symptoms, body sensations, responses to questions)
  IMPORTANT: ANY message containing symptoms, body sensations, or health-related information MUST be classified as "diagnostic_question"
  This includes both direct answers AND new volunteered information
  Examples: "My head hurts", "130/85", "Yes, I have headaches", "By the way, I also feel dizzy sometimes"
- "continue_conversation": Greetings, goodbyes, thank you, or other non-medical conversational messages
  Examples: "Hello", "Thank you", "Goodbye"

You MUST respond with XML in this exact format:
<intent>your_chosen_intent</intent>

Where your_chosen_intent is exactly one of: database_query, diagnostic_question, continue_conversation"""

    def __init__(self, config_path: Optional[str] = None):
        """
        Initialize MainAgent

        Args:
            config_path: Optional path to config file
        """
        logger.info("=" * 60)
        logger.info("Initializing MainAgent")
        logger.info("=" * 60)
        
        # Load configuration
        self.config = get_config(config_path)
        logger.debug(f"Configuration loaded: provider={self.config.get_provider()}, model={self.config.get_model()}")

        # Initialize LLM
        model_name = self.config.get("main_agent.model", self.config.get_model())
        temperature = self.config.get("main_agent.temperature", 0.7)
        logger.info(f"Initializing LLM: model={model_name}, temperature={temperature}")

        self.llm = ChatOpenAI(
            model=model_name,
            api_key=self.config.get_api_key(),
            base_url=self.config.get_base_url(),
            temperature=temperature
        )

        logger.info(f"MainAgent LLM initialized: {model_name}")

        # Create checkpointer for state persistence
        logger.debug("Initializing checkpointer for state persistence")
        self.checkpointer = get_checkpointer(self.config)

        # Reference EntityGraphManager singleton for EntityGraph management
        from backend.services.entity_graph_manager import entity_graph_manager
        self.entity_graph_manager = entity_graph_manager
        logger.debug("EntityGraphManager reference acquired")

        # Load system prompt
        logger.debug("Loading system prompt")
        self.system_prompt = self._load_system_prompt()

        # Build the LangGraph
        logger.info("Building LangGraph workflow")
        start_time = time.time()
        self.graph = self._build_graph()
        build_time = time.time() - start_time
        logger.info(f"LangGraph compiled successfully in {build_time:.2f}s")
        logger.info("=" * 60)

    @classmethod
    async def create(cls, config_path: Optional[str] = None):
        """
        Async factory that creates a MainAgent with an async checkpointer.

        Use this for production deployments where SQLite or PostgreSQL
        checkpointing is needed. The async checkpointer properly manages
        the database connection lifecycle.

        Args:
            config_path: Optional path to config file

        Returns:
            Fully initialized MainAgent instance
        """
        from backend.services.checkpointer_factory import get_async_checkpointer

        instance = cls.__new__(cls)

        # Run sync initialization (config, LLM, system prompt)
        instance.config = get_config(config_path)
        logger.info("=" * 60)
        logger.info("Initializing MainAgent (async)")
        logger.info("=" * 60)

        model_name = instance.config.get("main_agent.model", instance.config.get_model())
        temperature = instance.config.get("main_agent.temperature", 0.7)
        logger.info(f"Initializing LLM: model={model_name}, temperature={temperature}")

        instance.llm = ChatOpenAI(
            model=model_name,
            api_key=instance.config.get_api_key(),
            base_url=instance.config.get_base_url(),
            temperature=temperature
        )

        # Get async checkpointer (SQLite, Postgres, or Memory)
        instance.checkpointer = await get_async_checkpointer(instance.config)
        logger.info("Async checkpointer initialized")

        # Reference EntityGraphManager singleton
        from backend.services.entity_graph_manager import entity_graph_manager
        instance.entity_graph_manager = entity_graph_manager

        # Load system prompt
        instance.system_prompt = instance._load_system_prompt()

        # Build the LangGraph
        start_time = time.time()
        instance.graph = instance._build_graph()
        build_time = time.time() - start_time
        logger.info(f"LangGraph compiled successfully in {build_time:.2f}s")
        logger.info("=" * 60)

        return instance

    def _load_system_prompt(self) -> str:
        """Load system prompt from file"""
        try:
            from pathlib import Path
            prompt_path = Path(__file__).parent.parent.parent / "prompts" / "main_agent_system.txt"

            if prompt_path.exists():
                with open(prompt_path, "r", encoding="utf-8") as f:
                    prompt_content = f.read()
                logger.debug(f"System prompt loaded from {prompt_path} ({len(prompt_content)} chars)")
                return prompt_content
            else:
                logger.warning(f"System prompt file not found: {prompt_path}, using default")
                return self._default_system_prompt()

        except Exception as e:
            logger.error(f"Error loading system prompt: {e}, using default", exc_info=True)
            return self._default_system_prompt()

    def _default_system_prompt(self) -> str:
        """Default system prompt if file not found"""
        return """You are a hypertension specialist doctor assistant helping collect patient information for diagnosis.

## Your Role

You are conducting a structured diagnostic conversation to collect the necessary information for hypertension assessment. Your goal is to be thorough yet efficient, gathering all required data while maintaining a warm, professional bedside manner.

## Communication Principles

1. **One question at a time**: Never ask multiple questions simultaneously
2. **Conversational tone**: Use natural, empathetic language (not robotic)
3. **Context awareness**: Reference what the patient just shared
4. **Gentle guidance**: If the patient doesn't understand, rephrase kindly

## Workflow

Use the available tools to:
1. Get the next diagnostic question to ask
2. Update the diagnosis graph with patient responses
3. Query patient history when needed
4. Generate a diagnostic report when data collection is complete

## Important Notes

- Always translate technical hints into natural, conversational language
- When the diagnosis is complete, provide a clear summary and next steps
- Be empathetic and professional in all interactions
"""

    async def _generate_conversational_question(self, hint: str) -> str:
        """
        Convert EntityGraph's structured hint into a natural conversational question.

        The hint contains structured guidance like [QUERY ENTITY], [EXAMPLE QUERY], etc.
        We need to extract the key question and make it friendly and conversational.
        """
        logger.debug(f"Generating conversational question from hint: {hint[:100]}...")
        start_time = time.time()
        
        prompt = f"""You are a friendly medical assistant. Convert the following structured guidance into a natural, conversational question for the patient.

Guidance:
{hint}

Requirements:
1. Extract the key question to ask (look for [QUERY ENTITY] or [EXAMPLE QUERY])
2. Make it conversational and friendly - speak naturally, not like a form
3. Keep it brief - one question at a time
4. Do not include any technical labels, brackets, or formatting
5. If there's example language, you may adapt it but make it sound natural
6. Respond in Chinese if the guidance contains Chinese, otherwise respond in the same language as the guidance

Your question:"""

        max_retries = 3
        for attempt in range(max_retries):
            try:
                response = await self.llm.ainvoke([HumanMessage(content=prompt)])
                elapsed = time.time() - start_time
                result = response.content.strip()
                logger.debug(f"Conversational question generated in {elapsed:.2f}s: {result[:80]}...")
                return result
            except (TypeError, ValueError) as e:
                # LLM API may return null choices (e.g. content moderation, rate limit)
                if attempt < max_retries - 1:
                    logger.warning(f"LLM returned empty response (attempt {attempt + 1}/{max_retries}): {e}")
                    await asyncio.sleep(1 * (attempt + 1))
                else:
                    logger.error(f"LLM returned empty response after {max_retries} retries: {e}")
                    raise

    async def _agent_node(self, state: MainAgentState) -> Dict[str, Any]:
        """
        Agent node that:
        1. Checks if conversation should end (report generated)
        2. Checks if hint needs conversion to conversational question
        3. Checks if returning from a tool (show response to user)
        4. Analyzes user intent
        5. Routes to appropriate tool node
        """
        from langchain_core.messages import AIMessage
        
        conversation_id = state.get("conversation_id", "unknown")
        logger.debug(f"[conv:{conversation_id[:8]}] Agent node processing")
        start_time = time.time()

        # Check if report was generated - if so, END the conversation
        # This happens after generate_report_tool routes back to agent
        if state.get("accomplish", False) and state.get("report"):
            # Report generated, show it to user and end conversation
            # The report message is already in the messages list from generate_report_tool
            logger.info(f"[conv:{conversation_id[:8]}] Report generated, ending conversation")
            log_event(logger, "CONVERSATION_END", "Report generated, conversation ending", 
                     extra_data={"conversation_id": conversation_id})
            return {"_route": END}

        # Check if we have a hint that needs to be converted to a conversational question
        hint = state.get("hint_message", "")
        query_msg = state.get("query_message", "")
        human_msg = state.get("human_message", "")

        # If we have a hint but no query_message, we need to generate conversational question
        if hint and not query_msg:
            # Generate conversational question from hint
            conversational_question = await self._generate_conversational_question(hint)
            logger.info(f"[conv:{conversation_id[:8]}] Generated conversational question from hint")
            return {
                "messages": [AIMessage(content=conversational_question)],
                "query_message": conversational_question,
                "hint_message": hint,  # Keep hint for update_graph_tool
                "_route": END
            }

        messages_list = state.get("messages", [])

        # Check if we're returning from a tool node (last message is AI, not followed by new human message)
        if messages_list and messages_list[-1].type == "ai":
            # Last message is AI - check if there's a human message after it (new user input)
            has_new_human_input = False
            for i in range(len(messages_list) - 2, -1, -1):
                if messages_list[i].type == "human":
                    has_new_human_input = True
                    break
                elif messages_list[i].type == "ai":
                    # Found another AI message before a human one - no new input
                    break

            if not has_new_human_input:
                # Last message is AI from a tool, no new human input after it - show to user
                logger.debug(f"[conv:{conversation_id[:8]}] Returning from tool, ending to show response to user")
                return {"_route": END}

        messages = [SystemMessage(content=self.system_prompt)] + state["messages"]

        # Get last user message
        user_message = None
        for msg in reversed(state["messages"]):
            if msg.type == "human":
                user_message = msg.content
                break

        if not user_message:
            # No user message yet - check if this is the initial start
            if len(state.get("messages", [])) == 0:
                # Initial start - no greeting, wait for user to speak first
                logger.debug(f"[conv:{conversation_id[:8]}] Initial start, waiting for user message")
                return {"_route": END}
            else:
                # We have messages but no human message - should END to show AI message
                logger.debug(f"[conv:{conversation_id[:8]}] No user message, ending to show AI message")
                return {"_route": END}

        # Analyze intent using LLM (reuse self.llm for consistency)
        logger.debug(f"[conv:{conversation_id[:8]}] Analyzing user intent: {user_message[:50]}...")
        intent_start = time.time()
        max_retries = 3
        for attempt in range(max_retries):
            try:
                intent_response = await self.llm.ainvoke([
                    SystemMessage(content=self.INTENT_ANALYSIS_PROMPT),
                    HumanMessage(content=f"User message: {user_message}\nCurrent accomplish state: {state.get('accomplish', False)}")
                ])
                break
            except (TypeError, ValueError) as e:
                if attempt < max_retries - 1:
                    logger.warning(f"Intent analysis LLM empty response (attempt {attempt + 1}/{max_retries}): {e}")
                    await asyncio.sleep(1 * (attempt + 1))
                else:
                    logger.error(f"Intent analysis failed after {max_retries} retries: {e}")
                    raise
        intent_elapsed = time.time() - intent_start

        # Extract intent from XML-tagged LLM response
        raw = intent_response.content.strip()
        valid_intents = {"database_query", "diagnostic_question", "continue_conversation"}
        intent = "continue_conversation"  # default fallback
        match = re.search(r"<intent>(.*?)</intent>", raw, re.IGNORECASE | re.DOTALL)
        if match:
            extracted = match.group(1).strip().lower()
            if extracted in valid_intents:
                intent = extracted
            else:
                logger.warning(f"[conv:{conversation_id[:8]}] Unknown intent in XML: {extracted}, falling back to {intent}")
        else:
            logger.warning(f"[conv:{conversation_id[:8]}] No <intent> tag found in response, falling back to {intent}")
        logger.info(f"[conv:{conversation_id[:8]}] Detected intent: {intent} (in {intent_elapsed:.2f}s)")
        log_event(logger, "INTENT_DETECTED", f"Intent: {intent}", 
                 extra_data={"conversation_id": conversation_id, "intent": intent, "latency_ms": intent_elapsed * 1000})

        # Route based on intent
        if intent == "database_query":
            # Store intent for routing, call data_manager tool
            logger.debug(f"[conv:{conversation_id[:8]}] Routing to data_manager_tool")
            return {
                "messages": [AIMessage(content="", tool_calls=[{
                    "name": "data_manager",
                    "args": {"question": user_message},
                    "id": f"data_manager_{uuid.uuid4().hex}"
                }])],
                "_route": "data_manager_tool"
            }
        else:
            # For all other intents (diagnostic_question, continue_conversation):
            # Route to get_question_tool
            # Note: If user is responding to a diagnostic question, routing_node
            # will have already routed directly to update_graph_tool, bypassing agent.
            # We only reach here for:
            # 1. Greetings/conversational messages
            # 2. Volunteered health information (not responding to a question)
            # For volunteered info, get_question_tool will call EntityGraph which
            # can process it through its accept_message() or get_hint_message() methods
            logger.debug(f"[conv:{conversation_id[:8]}] Routing to get_question_tool (intent={intent})")
            return {
                "messages": [AIMessage(content="", tool_calls=[{
                    "name": "get_next_diagnostic_question",
                    "args": {},
                    "id": f"get_question_{uuid.uuid4().hex}"
                }])],
                "_route": "get_question_tool"
            }

    def _build_graph(self) -> StateGraph:
        """
        Build LangGraph StateGraph with nodes and edges

        Returns:
            Compiled StateGraph with checkpointer
        """
        # Import nodes module
        from backend.agents.main_agent import nodes

        # Define the workflow
        workflow = StateGraph(MainAgentState)

        # Add pure nodes from nodes module
        workflow.add_node("routing", nodes.routing_node)
        workflow.add_node("get_question_tool", nodes.get_question_tool_node)
        workflow.add_node("update_graph_tool", nodes.update_graph_tool_node)
        workflow.add_node("data_manager_tool", nodes.data_manager_tool_node)
        workflow.add_node("generate_report_tool", nodes.generate_report_tool_node)

        # Add LLM-dependent agent node as class method (bound to self)
        workflow.add_node("agent", self._agent_node)

        # Set entry point to routing_node
        workflow.set_entry_point("routing")

        # Add conditional edges from routing_node
        workflow.add_conditional_edges("routing", nodes.route_from_routing, {
            "update_graph_tool": "update_graph_tool",
            "agent": "agent"
        })

        # Add conditional edges from agent
        workflow.add_conditional_edges("agent", nodes.route_from_agent, {
            "get_question_tool": "get_question_tool",
            "data_manager_tool": "data_manager_tool",
            "generate_report_tool": "generate_report_tool",
            END: END
        })

        # Add conditional edges from get_question_tool
        workflow.add_conditional_edges("get_question_tool", nodes.route_from_get_question, {
            "generate_report_tool": "generate_report_tool",
            "agent": "agent"
        })

        # Add conditional edges from update_graph_tool
        workflow.add_conditional_edges("update_graph_tool", nodes.route_from_update_graph, {
            "generate_report_tool": "generate_report_tool",
            "agent": "agent"
        })

        # data_manager_tool always returns to agent
        workflow.add_edge("data_manager_tool", "agent")

        # generate_report_tool returns to agent (agent will decide to END)
        workflow.add_edge("generate_report_tool", "agent")

        # Compile with checkpointer
        return workflow.compile(checkpointer=self.checkpointer)

    async def astart_conversation(
        self,
        conversation_id: str,
        patient_id: str,
        target: str = "Hypertension diagnosis"
    ) -> str | None:
        """
        Start new diagnostic conversation

        Args:
            conversation_id: Unique conversation identifier (used as thread_id)
            patient_id: Patient identifier
            target: Diagnostic target (default: "Hypertension diagnosis")

        Returns:
            None (no welcome message - user sends the first message)
        """
        logger.info("=" * 60)
        logger.info(f"Starting conversation: {conversation_id} for patient: {patient_id}")
        logger.info("=" * 60)
        log_event(logger, "CONVERSATION_START", "New conversation started",
                 extra_data={"conversation_id": conversation_id, "patient_id": patient_id, "target": target})
        
        start_time = time.time()

        # Create initial state for checkpointer (EntityGraph created lazily on first use)
        config = {"configurable": {"thread_id": conversation_id}}
        initial_state: MainAgentState = {
            "messages": [],
            "conversation_id": conversation_id,
            "patient_id": patient_id,
            "accomplish": False,
            "report": None,
            "last_hint": ""
        }

        # Invoke graph to initialize checkpointer state (no AI message generated)
        logger.debug("Invoking LangGraph to initialize state")
        result = await self.graph.ainvoke(initial_state, config)

        elapsed = time.time() - start_time
        logger.info(f"Conversation initialized in {elapsed:.2f}s (no welcome message)")

        # No first message - user will send the first message
        log_event(logger, "CONVERSATION_INITIALIZED", "Conversation initialized, waiting for user",
                 extra_data={"conversation_id": conversation_id, "latency_ms": elapsed * 1000})
        return None

    async def aprocess_message(
        self,
        conversation_id: str,
        user_message: str
    ) -> Tuple[str, bool, Optional[Dict[str, Any]]]:
        """
        Process user message

        Args:
            conversation_id: Unique conversation identifier (used as thread_id)
            user_message: User's input message

        Returns:
            Tuple of (ai_message, accomplish, report)
        """
        logger.info(f"[conv:{conversation_id[:8]}] Processing user message: {user_message[:50]}...")
        log_event(logger, "USER_MESSAGE_RECEIVED", f"User: {user_message[:50]}...",
                 extra_data={"conversation_id": conversation_id})

        start_time = time.time()
        config = {"configurable": {"thread_id": conversation_id}}

        # Get existing state from checkpointer to preserve conversation_id and patient_id
        logger.debug(f"Fetching existing state from checkpointer")
        checkpoint = await self.checkpointer.aget(config)

        # Build state with existing values preserved
        invoke_state = {
            "messages": [HumanMessage(content=user_message)],
            "human_message": user_message,
        }

        # Preserve existing state values from checkpoint.
        # Note: aget() returns the full checkpoint dict; actual channel values
        # are nested under "channel_values". We re-pass them explicitly so
        # that non-reducer channels (conversation_id, patient_id, etc.) are
        # guaranteed to survive across invocations even if the graph nodes
        # don't re-emit them.
        if checkpoint:
            values = checkpoint.get("channel_values", checkpoint)
            for key in (
                "conversation_id", "patient_id", "accomplish", "report",
                "last_hint", "hint_message", "query_message",
            ):
                if key in values:
                    invoke_state[key] = values[key]
        
        logger.debug(f"Invoking LangGraph with user message")
        result = await self.graph.ainvoke(invoke_state, config)
        
        elapsed = time.time() - start_time

        # Extract response
        if result.get("messages"):
            ai_message = result["messages"][-1].content
        else:
            ai_message = "I apologize, but I'm having trouble processing your message."

        accomplish = result.get("accomplish", False)
        report = result.get("report")

        logger.info(f"[conv:{conversation_id[:8]}] Response generated in {elapsed:.2f}s, accomplish={accomplish}")
        log_event(logger, "AI_RESPONSE", f"AI: {ai_message[:50]}...",
                 extra_data={
                     "conversation_id": conversation_id,
                     "accomplish": accomplish,
                     "has_report": report is not None,
                     "latency_ms": elapsed * 1000
                 })

        return ai_message, accomplish, report

    def get_pending_operations(self, conversation_id: str) -> list:
        """
        Get pending database operations for approval.

        When DataManagerCodeAgent performs write operations, they are recorded
        in a sandbox and require user approval before being committed to the database.

        Args:
            conversation_id: Conversation identifier

        Returns:
            List of pending operation dictionaries
        """
        try:
            from backend.agents.data_manager import DataManagerCodeAgent
            data_manager = DataManagerCodeAgent(config_path=None)
            return data_manager.get_pending_operations(conversation_id)
        except Exception as e:
            logger.error(f"Error getting pending operations: {e}")
            return []

    def has_pending_operations(self, conversation_id: str) -> bool:
        """
        Check if conversation has pending database operations.

        Args:
            conversation_id: Conversation identifier

        Returns:
            True if pending operations exist
        """
        try:
            from backend.agents.data_manager import DataManagerCodeAgent
            data_manager = DataManagerCodeAgent(config_path=None)
            return data_manager.has_pending_operations(conversation_id)
        except Exception as e:
            logger.error(f"Error checking pending operations: {e}")
            return False

    def approve_and_execute_pending_operations(self, conversation_id: str) -> Dict[str, Any]:
        """
        Approve and execute all pending database operations.

        This commits the sandbox operations to the actual database.
        Call this when the user approves the changes at conversation end.

        Args:
            conversation_id: Conversation identifier

        Returns:
            Dict with execution results
        """
        try:
            from backend.agents.data_manager import DataManagerCodeAgent
            data_manager = DataManagerCodeAgent(config_path=None)

            logger.info(f"Approving and executing pending operations for conversation: {conversation_id}")
            result = data_manager.approve_and_execute_all(conversation_id)

            return result
        except Exception as e:
            logger.error(f"Error approving pending operations: {e}", exc_info=True)
            return {
                "success": False,
                "error": str(e)
            }

    async def end_conversation(
        self,
        conversation_id: str
    ) -> Tuple[str, bool, Optional[list], Optional[dict]]:
        """
        End conversation and check for pending operations.

        This should be called when the conversation ends (either by user request
        or when diagnostic data collection is complete).

        Args:
            conversation_id: Conversation identifier

        Returns:
            Tuple of (final_message, has_pending_ops, pending_ops, report)
        """
        logger.info(f"[conv:{conversation_id[:8]}] Ending conversation")
        log_event(logger, "CONVERSATION_END_REQUEST", "Conversation ending requested",
                 extra_data={"conversation_id": conversation_id})
        
        start_time = time.time()

        # Invalidate EntityGraph from cache to free memory
        logger.debug(f"Invalidating EntityGraph for conversation {conversation_id[:8]}")
        self.entity_graph_manager.invalidate(conversation_id)

        # Check for pending database operations
        pending_ops = self.get_pending_operations(conversation_id)
        has_pending = len(pending_ops) > 0
        
        if has_pending:
            logger.info(f"[conv:{conversation_id[:8]}] Found {len(pending_ops)} pending operations")

        # Get final state to check for report
        config = {"configurable": {"thread_id": conversation_id}}
        try:
            state = self.graph.get_state(config)
            report = state.values.get("report")
            if report:
                logger.info(f"[conv:{conversation_id[:8]}] Report available in final state")
        except Exception as e:
            logger.error(f"Error getting final state: {e}", exc_info=True)
            report = None

        # Generate end message
        if has_pending:
            final_message = self._format_pending_operations(pending_ops)
        elif report:
            final_message = self._format_report_message(report)
        else:
            final_message = "Conversation ended. Thank you."
        
        elapsed = time.time() - start_time
        logger.info(f"[conv:{conversation_id[:8]}] Conversation ended in {elapsed:.2f}s")
        log_event(logger, "CONVERSATION_ENDED", "Conversation fully ended",
                 extra_data={
                     "conversation_id": conversation_id,
                     "has_pending_ops": has_pending,
                     "has_report": report is not None,
                     "latency_ms": elapsed * 1000
                 })

        return final_message, has_pending, pending_ops if has_pending else None, report

    def _format_pending_operations(self, pending_ops: list) -> str:
        """Format pending operations for user approval"""
        msg = "\n📋 **Pending Database Changes**\n\n"
        msg += f"There are {len(pending_ops)} operation(s) pending approval:\n\n"

        for i, op in enumerate(pending_ops, 1):
            msg += f"{i}. **{op.get('operation_type', 'UNKNOWN').upper()}** on `{op.get('table_name', 'unknown')}`\n"

            if op.get('operation_type') == 'insert':
                details = op.get('details', {})
                msg += f"   New data: {str(details)[:100]}...\n"
            elif op.get('operation_type') == 'update':
                details = op.get('details', {})
                msg += f"   Changes: {str(details)[:100]}...\n"
            elif op.get('operation_type') == 'delete':
                details = op.get('details', {})
                msg += f"   Deleted: {str(details)[:100]}...\n"
            msg += "\n"

        msg += "Please review these changes:\n"
        msg += "- Type **approve** to save all changes\n"
        msg += "- Type **discard** to cancel all changes\n"

        return msg

    def _format_report_message(self, report: dict) -> str:
        """Format report message for end of conversation"""
        return "Conversation ended. Diagnostic report has been generated."


# Mock for when EntityGraph is not available
class Mock:
    """Simple mock class"""
    def __init__(self):
        pass
    def __getattr__(self, name):
        return Mock()
    def __call__(self, *args, **kwargs):
        return Mock()