"""
Migration State Machine - Governs valid state transitions for translation units.

Ensures that units progress through the pipeline correctly and
prevents invalid transitions (e.g., deploying untested code).
"""

from __future__ import annotations

import logging
from typing import Optional

from ..models import TranslationStatus, MigrationPhase

logger = logging.getLogger(__name__)


# Valid state transitions
VALID_TRANSITIONS: dict[TranslationStatus, set[TranslationStatus]] = {
    TranslationStatus.PENDING: {
        TranslationStatus.IN_PROGRESS,
        TranslationStatus.HUMAN_REVIEW,
    },
    TranslationStatus.IN_PROGRESS: {
        TranslationStatus.TRANSLATED,
        TranslationStatus.COMPILATION_FAILED,
        TranslationStatus.HUMAN_REVIEW,
    },
    TranslationStatus.COMPILATION_FAILED: {
        TranslationStatus.IN_PROGRESS,  # Retry
        TranslationStatus.HUMAN_REVIEW,  # Escalate
    },
    TranslationStatus.TRANSLATED: {
        TranslationStatus.VALIDATED,
        TranslationStatus.TESTS_FAILED,
    },
    TranslationStatus.TESTS_FAILED: {
        TranslationStatus.IN_PROGRESS,  # Re-translate
        TranslationStatus.HUMAN_REVIEW,  # Escalate
    },
    TranslationStatus.HUMAN_REVIEW: {
        TranslationStatus.APPROVED,
        TranslationStatus.IN_PROGRESS,  # Human sends back for re-work
        TranslationStatus.PENDING,      # Full restart
    },
    TranslationStatus.APPROVED: {
        TranslationStatus.VALIDATED,
    },
    TranslationStatus.VALIDATED: {
        TranslationStatus.DEPLOYED,
        TranslationStatus.HUMAN_REVIEW,  # Final review before deploy
    },
    TranslationStatus.DEPLOYED: {
        TranslationStatus.ROLLED_BACK,
    },
    TranslationStatus.ROLLED_BACK: {
        TranslationStatus.IN_PROGRESS,  # Try again
        TranslationStatus.HUMAN_REVIEW,
    },
}


class MigrationStateMachine:
    """
    Enforces valid state transitions and emits events on transitions.
    
    State Diagram:
    
    PENDING ──────────────────────────────────────────┐
      │                                                │
      ▼                                                ▼
    IN_PROGRESS ──▶ TRANSLATED ──▶ VALIDATED ──▶ DEPLOYED
      │    ▲            │              │              │
      │    │            ▼              │              ▼
      │    └──── COMPILATION_FAILED    │         ROLLED_BACK
      │    │            │              │              │
      │    │            ▼              │              │
      │    └──── TESTS_FAILED ─────────┘              │
      │                                               │
      └────────────── HUMAN_REVIEW ◀──────────────────┘
                         │
                         ▼
                      APPROVED ──▶ VALIDATED
    """

    def __init__(self):
        self._transition_log: list[dict] = []
        self._hooks: dict[TranslationStatus, list[callable]] = {}

    def can_transition(self, current: TranslationStatus, target: TranslationStatus) -> bool:
        """Check if a state transition is valid."""
        valid_targets = VALID_TRANSITIONS.get(current, set())
        return target in valid_targets

    def transition(
        self,
        unit_id: str,
        current: TranslationStatus,
        target: TranslationStatus,
        reason: str = "",
    ) -> bool:
        """
        Attempt a state transition. Returns True if successful.
        
        Logs the transition and fires any registered hooks.
        """
        if not self.can_transition(current, target):
            logger.error(
                f"Invalid transition for unit {unit_id}: "
                f"{current.value} → {target.value}"
            )
            return False

        self._transition_log.append({
            "unit_id": unit_id,
            "from": current.value,
            "to": target.value,
            "reason": reason,
        })

        logger.info(f"Unit {unit_id}: {current.value} → {target.value} ({reason})")

        # Fire hooks
        for hook in self._hooks.get(target, []):
            try:
                hook(unit_id, current, target)
            except Exception as e:
                logger.error(f"Hook error: {e}")

        return True

    def register_hook(self, target_state: TranslationStatus, callback: callable):
        """Register a callback to fire when a unit enters a specific state."""
        if target_state not in self._hooks:
            self._hooks[target_state] = []
        self._hooks[target_state].append(callback)

    def get_transition_history(self, unit_id: Optional[str] = None) -> list[dict]:
        """Get transition history, optionally filtered by unit."""
        if unit_id:
            return [t for t in self._transition_log if t["unit_id"] == unit_id]
        return self._transition_log.copy()
