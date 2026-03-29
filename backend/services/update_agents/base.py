"""
Base Update Agent - Abstract base class for EntityGraph node update handlers.

Implements Template Method pattern:
- update_node() orchestrates the workflow
- Subclasses implement match_node(), format_prompt(), get_exec_globals()
- Optional hooks: pre_execute_hook(), verify_result(), post_execute_hook()

Shared infrastructure:
- LLM code generation with retry loop
- Code extraction, validation, execution
- Result application to entity graph
"""

import re
import logging
import threading
from abc import ABC, abstractmethod
from typing import Dict, Any, Optional, Tuple, Callable
from pathlib import Path
from datetime import datetime

from langchain.schema import AIMessage, SystemMessage, HumanMessage
from langchain_openai import ChatOpenAI
from sqlalchemy.orm import Session

from backend.config.config_manager import get_config
from drhyper.utils.logging import get_logger

logger = get_logger(__name__)


class BaseUpdateAgent(ABC):
    """
    Abstract base class for update handlers.

    Template Method:
        update_node() -> pre_execute_hook() -> format_prompt() ->
        _generate_and_execute_code() -> verify_result() -> post_execute_hook()

    Subclasses must implement:
        - match_node(): Whether to handle a given node
        - format_prompt(): Build the LLM prompt
        - get_exec_globals(): Define the code execution environment
        - handler_name: Human-readable name for logging
    """

    # System message for LLM code generation (shared by all handlers)
    SYSTEM_MESSAGE = """You are generating Python code to update EntityGraph nodes.

IMPORTANT: The execution environment provides these variables:
- `patient_id`: The patient identifier (DO NOT hardcode, use this variable)
- `sandbox`: Database session for all operations
- `MetricCRUD`: CRUD operations for health metrics (includes get_latest_record, get_metric_metadata)
- `patient_crud`: CRUD operations for patients
- `node_id`: The ID of the node to update
- `datetime`: datetime module for timestamp operations
- `result`: Dictionary to store results (USE THIS to pass values back)

CRITICAL RULES:
1. DO NOT use 'return' statements - this code runs in exec(), not a function
2. DO NOT access entity_graph directly (no entity_graph.nodes or entity_graph.entity_graph.nodes)
3. ALWAYS use result variables to pass values back:
   - For metric updates: result["node_value"] = new_value, result["updated"] = True
   - For symptom updates: result["node_status"] = new_status, result["node_value"] = value
   - For time decay: result["new_confidence"] = calculated_value
4. Handle errors gracefully with result["updated"] = False and result["reason"]

The system will automatically apply the result values to the entity graph.
You only need to set the appropriate result variables.

Generate code that:
1. Uses `patient_id` to query the database
2. Extracts the appropriate value
3. Sets result variables (result["node_value"], result["updated"], etc.)
4. Handles errors gracefully

Return ONLY the Python code without markdown code blocks."""

    def __init__(self, session_factory: Callable[[], Session], config_path: Optional[str] = None):
        # Support both SessionLocal (callable factory) and existing Session instances
        # for backward compatibility with tests and sync code paths.
        if isinstance(session_factory, Session):
            self._session_factory = lambda: session_factory
            self._owns_session = False
        else:
            self._session_factory = session_factory
            self._owns_session = True
        # Thread-local storage for per-thread DB session
        self._thread_local = threading.local()

        self.config = get_config(config_path)
        self.max_retries = 3
        self._config_path = config_path

        model_name = self.config.get("main_agent.model", self.config.get_model())
        temperature = self.config.get("main_agent.temperature", 0.7)

        self.model = ChatOpenAI(
            model=model_name,
            api_key=self.config.get_api_key(),
            base_url=self.config.get_base_url(),
            temperature=temperature,
        )

        self._current_patient_id: Optional[str] = None
        logger.info(f"{self.__class__.__name__} initialized with model={model_name}")

    @property
    def db(self) -> Session:
        """Thread-local DB session. Each thread gets its own session."""
        return getattr(self._thread_local, 'db', None)

    @db.setter
    def db(self, value):
        self._thread_local.db = value

    # ---- Template Method ----

    def update_node(
        self,
        entity_graph,
        node_id: str,
        patient_id: str,
        node_data: Dict[str, Any],
    ) -> bool:
        """
        Orchestrate the full update for a single node.

        Creates a dedicated DB session for thread safety when called from
        concurrent contexts (e.g., update_all_nodes_async).

        Workflow:
        1. pre_execute_hook()  -> None means skip
        2. format_prompt()     -> prompt
        3. _generate_and_execute_code() -> retry loop
        4. verify_result()     -> post-check
        5. post_execute_hook()

        Returns True if update was successful or node was skipped.
        """
        self._current_patient_id = patient_id
        self._thread_local.db = self._session_factory()

        try:
            # Step 1: Pre-execution hook
            modified_data = self.pre_execute_hook(node_id, node_data)
            if modified_data is None:
                logger.debug(f"[{self.handler_name}] Skipping node {node_id} (pre_execute_hook returned None)")
                return True  # Skipped, not failed

            # Step 2: Build prompt
            prompt = self.format_prompt(node_id, modified_data, patient_id)

            # Step 3: Generate and execute code with retry loop
            success, result = self._generate_and_execute_code(
                entity_graph, node_id, patient_id, prompt
            )

            # Step 4: Verify result
            if success and result:
                verified = self.verify_result(result, modified_data)
                if not verified:
                    logger.warning(
                        f"[{self.handler_name}] Result verification failed for node {node_id}: {result}"
                    )
                    success = False

            # Step 5: Post-execution hook
            self.post_execute_hook(entity_graph, node_id, modified_data, success, result)

            return success
        finally:
            if self._owns_session:
                self._thread_local.db.close()
            self._thread_local.db = None

    # ---- Abstract Methods ----

    @abstractmethod
    def match_node(self, node_data: Dict[str, Any]) -> bool:
        """Return True if this handler should process the given node."""

    @abstractmethod
    def format_prompt(
        self,
        node_id: str,
        node_data: Dict[str, Any],
        patient_id: str,
    ) -> str:
        """Build the LLM prompt from node data and return formatted string."""

    @abstractmethod
    def get_exec_globals(
        self,
        node_id: str,
        node_data: Dict[str, Any],
        patient_id: str,
    ) -> Dict[str, Any]:
        """Return the dict of variables injected into exec() sandbox."""

    @property
    @abstractmethod
    def handler_name(self) -> str:
        """Human-readable name for logging/stats."""

    # ---- Optional Overrides (sensible defaults) ----

    def pre_execute_hook(
        self,
        node_id: str,
        node_data: Dict[str, Any],
    ) -> Optional[Dict[str, Any]]:
        """
        Pre-execution hook. Return modified node_data, or None to skip the node.
        """
        return node_data

    def verify_result(
        self,
        result: Dict[str, Any],
        node_data: Dict[str, Any],
    ) -> bool:
        """Verify the code execution result is correct."""
        if result.get("updated"):
            return True
        if "new_confidence" in result:
            return True
        return False

    def post_execute_hook(
        self,
        entity_graph,
        node_id: str,
        node_data: Dict[str, Any],
        success: bool,
        result: Optional[Dict[str, Any]],
    ) -> None:
        """Post-execution hook. Default: no-op."""
        pass

    # ---- Concrete Methods (shared infrastructure) ----

    def _generate_and_execute_code(
        self,
        entity_graph,
        node_id: str,
        patient_id: str,
        prompt: str,
    ) -> Tuple[bool, Optional[Dict[str, Any]]]:
        """
        Generate code with LLM and execute with retry loop.

        Args:
            entity_graph: EntityGraph instance
            node_id: Node ID to update
            patient_id: Patient identifier
            prompt: Formatted prompt for LLM

        Returns:
            Tuple of (success, result_dict)
        """
        logger.info(f"[{self.handler_name}] Starting code generation for node {node_id}")
        logger.debug(f"[{self.handler_name}] Prompt length: {len(prompt)} chars")

        for attempt in range(self.max_retries):
            try:
                logger.info(f"[{self.handler_name}] Attempt {attempt + 1}/{self.max_retries} for node {node_id}")

                # Generate code using LLM
                response = self.model.invoke([
                    SystemMessage(content=self.SYSTEM_MESSAGE),
                    HumanMessage(content=prompt),
                ])

                # Extract code from response
                code = self._extract_code(response.content)

                if not code:
                    logger.warning(f"[{self.handler_name}] No code extracted (attempt {attempt + 1})")
                    prompt += "\n\nPlease generate valid Python code."
                    continue

                logger.info(f"[{self.handler_name}] Code extracted ({len(code)} chars)")
                logger.info(f"[{self.handler_name}] Generated code (first 300 chars):\n{code[:300]}...")

                # Validate code
                is_valid, error_msg = self._validate_code(code, node_id)
                if not is_valid:
                    logger.warning(f"[{self.handler_name}] Validation failed: {error_msg}")
                    prompt += f"\n\nPrevious error: {error_msg}\nPlease fix and regenerate code."
                    continue

                # Execute code
                logger.info(f"[{self.handler_name}] Executing generated code for node {node_id}...")
                success, result = self._execute_code(
                    code, patient_id, entity_graph, node_id, self.handler_name
                )

                if success:
                    logger.info(f"[{self.handler_name}] SUCCESS: Node {node_id} updated (attempt {attempt + 1})")
                    logger.info(f"[{self.handler_name}] Result: {result}")
                    return True, result

                # Execution failed - retry with error feedback
                error_message = result.get("error", "Unknown error")
                logger.warning(f"[{self.handler_name}] FAILED: {error_message}")
                prompt += f"\n\nPrevious error: {error_message}\nPlease fix and regenerate code."

            except Exception as e:
                logger.error(f"[{self.handler_name}] EXCEPTION: {e}", exc_info=True)
                prompt += f"\n\nPrevious exception: {str(e)}\nPlease fix and regenerate code."

        logger.error(f"[{self.handler_name}] FAILED: Node {node_id} not updated after {self.max_retries} attempts")
        return False, None

    def _extract_code(self, response_content: str) -> str:
        """Extract Python code from LLM response."""
        content = response_content.strip()

        # Try python markdown code block
        match = re.search(r"```python\s*(.*?)\s*```", content, re.DOTALL)
        if match:
            return match.group(1).strip()

        # Try generic code block
        match = re.search(r"```\s*(.*?)\s*```", content, re.DOTALL)
        if match:
            return match.group(1).strip()

        return content

    def _validate_code(self, code: str, node_id: str) -> Tuple[bool, Optional[str]]:
        """Validate generated code before execution."""
        if re.search(r'\breturn\b', code):
            return False, f"Code contains 'return' statement (not allowed in exec) for node {node_id}"

        if re.search(r'entity_graph\.nodes\[', code):
            return False, f"Direct entity_graph access not allowed (use result variables) for node {node_id}"

        if re.search(r'entity_graph\.entity_graph\.nodes\[', code):
            return False, f"Direct entity_graph access not allowed (use result variables) for node {node_id}"

        try:
            compile(code, '<string>', 'exec')
        except SyntaxError as e:
            return False, f"Syntax error in generated code for node {node_id}: {str(e)}"

        return True, None

    def _execute_code(
        self,
        code: str,
        patient_id: str,
        entity_graph,
        node_id: str,
        node_type: str,
    ) -> Tuple[bool, Dict[str, Any]]:
        """
        Execute generated code in controlled environment.

        Uses get_exec_globals() to build the sandbox variables.
        Applies result to the entity graph.
        """
        logger.info(f"[{self.handler_name}] Preparing execution environment for node {node_id}")

        try:
            node_data = entity_graph.entity_graph.nodes[node_id]
            exec_globals = self.get_exec_globals(node_id, node_data, patient_id)

            logger.info(f"[{self.handler_name}] Executing code...")
            exec(code, exec_globals)

            result = exec_globals.get("result", {})
            logger.debug(f"[{self.handler_name}] Execution result: {result}")

            success = self._apply_result_to_graph(entity_graph, node_id, node_type, result)

            if success:
                logger.info(f"[{self.handler_name}] SUCCESS: Node {node_id} updated")
                return True, result

            logger.warning(f"[{self.handler_name}] Code executed but updated=False: {result.get('reason', 'Unknown')}")
            return False, {"error": result.get("reason", "Update returned updated=False")}

        except Exception as e:
            logger.error(f"[{self.handler_name}] EXCEPTION during execution: {e}", exc_info=True)
            logger.error(f"[{self.handler_name}] Code that failed:\n{code}")
            return False, {"error": str(e)}

    def _apply_result_to_graph(
        self,
        entity_graph,
        node_id: str,
        node_type: str,
        result: Dict[str, Any],
    ) -> bool:
        """Apply result variables to entity graph."""
        if not result.get("updated") and node_type != "time_decay":
            return False

        node_data = entity_graph.entity_graph.nodes[node_id]

        # Apply value update
        if "node_value" in result:
            old_value = node_data.get("value")
            node_data["value"] = result["node_value"]
            logger.info(f"[APPLY] Node {node_id} value: {old_value} -> {result['node_value']}")

        # Apply status update
        if "node_status" in result:
            old_status = node_data.get("status")
            new_status = result["node_status"]

            STATUS_MAP = {
                "updated": 2, "active": 2, "confirmed": 2,
                "verified": 2, "high_confidence": 2,
                "resolved": 0, "inactive": 0,
                "unconfirmed": 0, "unknown": 0, "no_data": 0,
            }

            if isinstance(new_status, str):
                new_status = STATUS_MAP.get(new_status.lower(), 1)

            if not isinstance(new_status, (int, float)) or new_status not in (0, 1, 2):
                logger.warning(f"[APPLY] Invalid status {new_status} for node {node_id}, defaulting to 1")
                new_status = 1

            node_data["status"] = int(new_status)
            logger.info(f"[APPLY] Node {node_id} status: {old_status} -> {int(new_status)}")

        # Apply confidence update
        if "new_confidence" in result:
            old_confidence = node_data.get("confidence", 1.0)
            node_data["confidence"] = result["new_confidence"]
            logger.info(f"[APPLY] Node {node_id} confidence: {old_confidence} -> {result['new_confidence']}")

        # Apply timestamp
        if "measured_at" in result:
            try:
                node_data["last_updated"] = datetime.fromisoformat(result["measured_at"])
            except (ValueError, TypeError):
                node_data["last_updated"] = datetime.now()
        else:
            node_data["last_updated"] = datetime.now()

        return True

    def _load_template(self, template_name: str) -> str:
        """Load a prompt template from the prompts directory."""
        template_path = Path(__file__).parent.parent.parent / "prompts" / f"update_agent_{template_name}.txt"
        try:
            if template_path.exists():
                return template_path.read_text(encoding="utf-8")
            else:
                logger.warning(f"Prompt template not found: {template_path}")
                return self._get_default_prompt(template_name)
        except Exception as e:
            logger.error(f"Error loading prompt template {template_name}: {e}")
            return self._get_default_prompt(template_name)

    def _get_default_prompt(self, prompt_type: str) -> str:
        """Get default prompt if file not found."""
        defaults = {
            "metric": "Query latest metric using MetricCRUD.get_latest_record(sandbox, patient_id, metric_name) and update node value.",
            "symptom": "Query symptoms using patient_crud.get_symptoms(sandbox, patient_id) and update node status.",
            "time_decay": "Apply time decay to node confidence based on last_updated timestamp.",
        }
        return defaults.get(prompt_type, "Update node data.")

    def __repr__(self):
        return f"{self.__class__.__name__}(model={self.config.get_model()})"
