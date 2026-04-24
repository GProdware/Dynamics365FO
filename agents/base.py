"""
Base agent: wraps the Anthropic Messages API with MCP tool-use support,
prompt caching on system prompts, and structured output parsing.
"""

from __future__ import annotations

import json
import logging
import time
from pathlib import Path
from typing import Any

import anthropic
from anthropic.types import (
    ContentBlock,
    Message,
    MessageParam,
    TextBlock,
    ToolUseBlock,
)

from config import get_settings

logger = logging.getLogger(__name__)

PROMPTS_DIR = Path(__file__).parent.parent / "prompts"


def _load_prompt(filename: str) -> str:
    return (PROMPTS_DIR / filename).read_text(encoding="utf-8")


class BaseAgent:
    """
    Shared agent scaffolding.

    Subclasses set:
      - model: str
      - system_prompt_file: str  (relative to prompts/)
      - tools: list[dict]        (MCP tool schemas forwarded to Claude)
      - max_tokens: int
    """

    model: str = "claude-sonnet-4-6"
    system_prompt_file: str = ""
    tools: list[dict[str, Any]] = []
    max_tokens: int = 8096

    def __init__(self, mcp_tools: list[dict[str, Any]] | None = None) -> None:
        s = get_settings()
        self._client = anthropic.Anthropic(api_key=s.anthropic_api_key.get_secret_value())
        self._system_prompt = _load_prompt(self.system_prompt_file) if self.system_prompt_file else ""
        # MCP tools override the class-level tools if provided
        if mcp_tools is not None:
            self.tools = mcp_tools

    # ------------------------------------------------------------------
    # Core run loop — handles tool-use automatically
    # ------------------------------------------------------------------

    def run(
        self,
        user_message: str,
        *,
        extra_context: str = "",
        tool_executor: "ToolExecutor | None" = None,
        use_extended_thinking: bool = False,
    ) -> tuple[str, int]:
        """
        Run the agent loop. Returns (final_text_output, total_tokens_used).

        tool_executor: callable(tool_name, tool_input) -> Any
        """
        messages: list[MessageParam] = []
        if extra_context:
            messages.append({"role": "user", "content": extra_context})
            messages.append({"role": "assistant", "content": "Understood. Ready to proceed."})

        messages.append({"role": "user", "content": user_message})

        total_tokens = 0
        final_text = ""

        while True:
            kwargs: dict[str, Any] = {
                "model": self.model,
                "max_tokens": self.max_tokens,
                "messages": messages,
                "system": [
                    {
                        "type": "text",
                        "text": self._system_prompt,
                        "cache_control": {"type": "ephemeral"},  # prompt caching
                    }
                ] if self._system_prompt else [],
            }

            if self.tools:
                kwargs["tools"] = self.tools

            if use_extended_thinking:
                kwargs["thinking"] = {"type": "enabled", "budget_tokens": 10000}

            response: Message = self._client.messages.create(**kwargs)
            total_tokens += response.usage.input_tokens + response.usage.output_tokens

            # Collect text output and any tool calls
            tool_calls: list[ToolUseBlock] = []
            for block in response.content:
                if isinstance(block, TextBlock):
                    final_text = block.text
                elif isinstance(block, ToolUseBlock):
                    tool_calls.append(block)

            # If no tool calls, we're done
            if not tool_calls or response.stop_reason == "end_turn":
                break

            # Execute tool calls and feed results back
            if tool_executor is None:
                logger.warning("Tool calls returned but no tool_executor provided")
                break

            messages.append({"role": "assistant", "content": response.content})
            tool_results = []
            for tc in tool_calls:
                start = time.monotonic()
                try:
                    result = tool_executor(tc.name, tc.input)
                    result_text = json.dumps(result, default=str, indent=2)
                except Exception as exc:
                    result_text = json.dumps({"error": str(exc)})
                elapsed = time.monotonic() - start
                logger.debug("Tool %s completed in %.2fs", tc.name, elapsed)
                tool_results.append({
                    "type": "tool_result",
                    "tool_use_id": tc.id,
                    "content": result_text,
                })

            messages.append({"role": "user", "content": tool_results})

            if response.stop_reason == "end_turn":
                break

        return final_text, total_tokens

    # ------------------------------------------------------------------
    # JSON extraction helper
    # ------------------------------------------------------------------

    @staticmethod
    def extract_json(text: str) -> Any:
        """Extract the first JSON object or array from a text response."""
        import re

        # Try fenced code block first
        match = re.search(r"```(?:json)?\s*(\{.*?\}|\[.*?\])\s*```", text, re.DOTALL)
        if match:
            return json.loads(match.group(1))

        # Try bare JSON
        match = re.search(r"(\{.*\}|\[.*\])", text, re.DOTALL)
        if match:
            return json.loads(match.group(1))

        raise ValueError(f"No JSON found in response: {text[:500]}")


# Type alias
ToolExecutor = Any
