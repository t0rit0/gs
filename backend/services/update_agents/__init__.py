"""
Update Agents - LLM-based Code Generation for EntityGraph Node Updates

Provides a parent class (BaseUpdateAgent) with subclasses for different
node update strategies:
- MetricUpdateHandler: Health metric nodes (blood pressure, glucose, etc.)
- SymptomUpdateHandler: Symptom nodes (headache, fever, etc.)
- TimeDecayUpdateHandler: Time-based confidence decay (all nodes)

Usage:
    from backend.services.update_agents import (
        BaseUpdateAgent,
        MetricUpdateHandler,
        SymptomUpdateHandler,
        TimeDecayUpdateHandler,
        HandlerRegistry,
    )
"""

from backend.services.update_agents.base import BaseUpdateAgent
from backend.services.update_agents.metric_handler import MetricUpdateHandler
from backend.services.update_agents.symptom_handler import SymptomUpdateHandler
from backend.services.update_agents.time_decay_handler import TimeDecayUpdateHandler
from backend.services.update_agents.registry import HandlerRegistry

__all__ = [
    "BaseUpdateAgent",
    "MetricUpdateHandler",
    "SymptomUpdateHandler",
    "TimeDecayUpdateHandler",
    "HandlerRegistry",
]
