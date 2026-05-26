"""
Base Agent class - all migration agents inherit from this.

Each agent is a specialized AI worker that:
1. Receives a task payload
2. Constructs an LLM prompt with relevant context
3. Calls the LLM (or local tool)
4. Parses and validates the response
5. Returns structured output

Agents are stateless - all state is in the TranslationUnit and message payloads.
"""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from typing import Any, Optional
from dataclasses import dataclass, field

logger = logging.getLogger(__name__)


@dataclass
class AgentConfig:
    """Configuration shared by all agents."""
    model: str = "claude-sonnet-4-20250514"  # LLM model to use
    temperature: float = 0.1              # Low temp for deterministic code generation
    max_tokens: int = 8192
    timeout_seconds: float = 120.0
    max_retries: int = 3
    rag_enabled: bool = True              # Use RAG for context retrieval
    rag_top_k: int = 10                   # Number of similar code examples to retrieve
    vector_db_collection: str = "migration_patterns"


@dataclass
class AgentContext:
    """Context provided to an agent for task execution."""
    project_name: str = ""
    source_language: str = "c"
    target_language: str = "rust"
    rust_edition: str = "2024"
    # RAG-retrieved similar translation examples
    similar_translations: list[dict[str, str]] = field(default_factory=list)
    # Previously translated modules (for consistency)
    translated_modules: list[str] = field(default_factory=list)
    # Project-specific conventions
    naming_conventions: dict[str, str] = field(default_factory=dict)
    # External crate dependencies available
    available_crates: list[str] = field(default_factory=list)


class BaseAgent(ABC):
    """
    Abstract base class for all migration agents.
    
    Lifecycle:
    1. __init__ - Configure the agent
    2. execute() - Run the agent's task
    3. _build_prompt() - Construct the LLM prompt
    4. _call_llm() - Make the API call
    5. _parse_response() - Extract structured data from LLM output
    6. _validate_output() - Verify the output meets quality standards
    """

    def __init__(self, config: Optional[AgentConfig] = None):
        self.config = config or AgentConfig()
        self.name = self.__class__.__name__
        self.logger = logging.getLogger(f"agent.{self.name}")

    async def execute(self, task: dict[str, Any], context: Optional[AgentContext] = None) -> dict[str, Any]:
        """
        Main entry point for agent execution.
        
        Args:
            task: The task payload from the scheduler
            context: Additional context (RAG results, project info)
            
        Returns:
            Structured result dictionary
        """
        self.logger.info(f"Executing task: {task.get('action', 'default')}")
        context = context or AgentContext()

        try:
            # Step 1: Build the prompt
            prompt = self._build_prompt(task, context)

            # Step 2: Call the LLM
            raw_response = await self._call_llm(prompt)

            # Step 3: Parse the response
            parsed = self._parse_response(raw_response)

            # Step 4: Validate the output
            validation = self._validate_output(parsed, task)
            if not validation["valid"]:
                self.logger.warning(f"Output validation failed: {validation['issues']}")
                # Retry with feedback
                return await self._retry_with_feedback(task, context, parsed, validation)

            return parsed

        except Exception as e:
            self.logger.error(f"Agent execution failed: {e}")
            return {"success": False, "error": str(e)}

    @abstractmethod
    def _build_prompt(self, task: dict[str, Any], context: AgentContext) -> str:
        """Build the LLM prompt for this agent's specific task."""
        ...

    @abstractmethod
    def _parse_response(self, response: str) -> dict[str, Any]:
        """Parse the LLM's raw text response into structured data."""
        ...

    def _validate_output(self, output: dict[str, Any], task: dict[str, Any]) -> dict[str, Any]:
        """Validate the parsed output. Override for agent-specific validation."""
        return {"valid": True, "issues": []}

    async def _call_llm(self, prompt: str) -> str:
        """
        Call the LLM API.
        
        In production, this would:
        - Route to the configured model (Claude/GPT-4/local)
        - Include system prompt for the agent's role
        - Handle rate limiting and retries
        - Log token usage for cost tracking
        """
        # Placeholder - in production, replace with actual LLM API call
        self.logger.debug(f"LLM call with {len(prompt)} chars")
        return f"[LLM Response for {self.name}]"

    async def _retry_with_feedback(
        self,
        task: dict[str, Any],
        context: AgentContext,
        previous_output: dict[str, Any],
        validation: dict[str, Any],
    ) -> dict[str, Any]:
        """Retry the task with feedback about what went wrong."""
        feedback_prompt = self._build_feedback_prompt(
            task, previous_output, validation["issues"]
        )
        raw_response = await self._call_llm(feedback_prompt)
        return self._parse_response(raw_response)

    def _build_feedback_prompt(
        self,
        task: dict[str, Any],
        previous_output: dict[str, Any],
        issues: list[str],
    ) -> str:
        """Build a follow-up prompt incorporating feedback."""
        return (
            f"Your previous output had issues:\n"
            f"{chr(10).join(f'- {issue}' for issue in issues)}\n\n"
            f"Previous output:\n{previous_output}\n\n"
            f"Please fix these issues and try again."
        )
