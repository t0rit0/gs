"""
Preset Generation Service — Background task manager for auto-generating metric presets.

Triggers PresetGeneratorAgent in the background when new metric records are
imported via API. Uses asyncio.to_thread for non-blocking execution with
debounce to prevent duplicate generation for the same metric.
"""

import asyncio
import threading

from backend.services.preset_yaml_loader import get_yaml_metric_names
from drhyper.utils.logging import get_logger

logger = get_logger(__name__)

# Singleton instance
_preset_generation_service: "PresetGenerationService | None" = None


def get_preset_generation_service() -> "PresetGenerationService":
    """Get or create the singleton PresetGenerationService."""
    global _preset_generation_service
    if _preset_generation_service is None:
        _preset_generation_service = PresetGenerationService()
    return _preset_generation_service


class PresetGenerationService:
    """
    Manages background metric preset generation.

    Key features:
    - Fire-and-forget: trigger_generation() returns immediately
    - Debounce: skips metrics already being generated
    - Thread-safe: uses threading.Lock for state management
    - Non-blocking: uses asyncio.to_thread for background execution
    """

    def __init__(self):
        self._lock = threading.Lock()
        self._processing: set[str] = set()

    def trigger_generation(self, patient_id: str, metric_name: str) -> None:
        """
        Trigger preset generation in the background.

        Called from API endpoint after successful record creation.
        Non-blocking — returns immediately.

        Args:
            patient_id: Patient ID (used for data sampling).
            metric_name: Metric name to generate presets for.
        """
        # Skip metrics that already have YAML config
        if metric_name in get_yaml_metric_names():
            return

        # Debounce: skip if already being generated
        with self._lock:
            if metric_name in self._processing:
                logger.debug(f"Preset generation already in progress for '{metric_name}', skipping")
                return
            self._processing.add(metric_name)

        # Fire and forget — use threading as fallback if no event loop
        try:
            loop = asyncio.get_running_loop()
            loop.create_task(self._run_async(patient_id, metric_name))
        except RuntimeError:
            # No running event loop — use plain thread
            thread = threading.Thread(
                target=self._run_sync,
                args=(patient_id, metric_name),
                daemon=True,
            )
            thread.start()

    async def _run_async(self, patient_id: str, metric_name: str) -> None:
        """Run generation in a thread pool."""
        try:
            await asyncio.to_thread(self._run_sync, patient_id, metric_name)
        except Exception as e:
            logger.error(f"Background preset generation failed for '{metric_name}': {e}")
        finally:
            with self._lock:
                self._processing.discard(metric_name)

    def _run_sync(self, patient_id: str, metric_name: str) -> None:
        """Synchronous generation logic."""
        try:
            from backend.agents.preset_generator import PresetGeneratorAgent

            logger.info(f"Starting background preset generation for '{metric_name}'")

            agent = PresetGeneratorAgent()
            result = agent.generate(metric_name=metric_name, patient_id=patient_id)

            if result["success"]:
                logger.info(f"Preset generation completed for '{metric_name}': {result.get('message', '')[:100]}")
            else:
                logger.warning(f"Preset generation failed for '{metric_name}': {result.get('error', 'unknown')}")
        except Exception as e:
            logger.error(f"Preset generation error for '{metric_name}': {e}")
        finally:
            with self._lock:
                self._processing.discard(metric_name)
