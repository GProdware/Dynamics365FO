"""Summary Agent — extracts True Intent from a DevOps work item."""

import logging
from typing import Any

from agents.base import BaseAgent
from config import get_settings
from models import WorkItem

logger = logging.getLogger(__name__)


class SummaryAgent(BaseAgent):
    system_prompt_file = "summary.md"
    max_tokens = 2048

    def __init__(self) -> None:
        super().__init__(mcp_tools=[])  # Summary agent needs no tools
        self.model = get_settings().summary_model

    def summarize(self, work_item: WorkItem) -> dict[str, Any]:
        """
        Analyze the work item and return the structured True Intent JSON.
        """
        prompt = f"""Analyze the following Azure DevOps work item and extract the True Intent.

Work Item #{work_item.id}:

{work_item.full_text}

Return your analysis as a JSON object following the exact format in your instructions."""

        text, tokens = self.run(prompt)
        logger.info("Summary agent used %d tokens for work item #%d", tokens, work_item.id)

        try:
            result: dict[str, Any] = self.extract_json(text)
        except ValueError:
            # Fallback: construct minimal summary from raw text
            result = {
                "true_intent": work_item.title,
                "business_context": work_item.description[:500],
                "functional_areas": [],
                "affected_objects": [],
                "key_requirements": [],
                "out_of_scope": [],
                "ambiguities": [],
                "priority": "Medium",
                "estimated_complexity": "Moderate",
                "_raw_response": text,
            }

        return result
