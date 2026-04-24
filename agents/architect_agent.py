"""Architect Agent — Fit/Gap analysis and technical design with user approval gate."""

import logging
from typing import Any

from agents.base import BaseAgent
from config import get_settings
from mcp_server.tools import metadata as metadata_tools
from models import ArchitectureDesign, FitGapItem, FitGapStatus, WorkItem, XppObject, XppObjectType

logger = logging.getLogger(__name__)


def _build_metadata_tools() -> list[dict[str, Any]]:
    """Return MCP tool schemas the Architect uses to inspect the existing codebase."""
    return [
        {
            "name": "search_objects",
            "description": "Search existing AOT objects by type and/or name pattern",
            "input_schema": {
                "type": "object",
                "properties": {
                    "object_type": {"type": "string"},
                    "name_pattern": {"type": "string"},
                    "model": {"type": "string"},
                },
            },
        },
        {
            "name": "get_table",
            "description": "Read existing table metadata (fields, indexes)",
            "input_schema": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "model": {"type": "string"},
                },
                "required": ["name"],
            },
        },
        {
            "name": "get_class_source",
            "description": "Read X++ class method sources",
            "input_schema": {
                "type": "object",
                "properties": {
                    "class_name": {"type": "string"},
                    "model": {"type": "string"},
                },
                "required": ["class_name"],
            },
        },
        {
            "name": "get_object_xml",
            "description": "Return raw XML of any AOT object for inspection",
            "input_schema": {
                "type": "object",
                "properties": {
                    "object_type": {"type": "string"},
                    "name": {"type": "string"},
                    "model": {"type": "string"},
                },
                "required": ["object_type", "name"],
            },
        },
    ]


def _read_only_executor(tool_name: str, tool_input: dict[str, Any]) -> Any:
    """Execute read-only metadata tools for the Architect."""
    match tool_name:
        case "search_objects":
            return metadata_tools.search_objects(**tool_input)
        case "get_table":
            return metadata_tools.get_table(**tool_input)
        case "get_class_source":
            return metadata_tools.get_class_source(**tool_input)
        case "get_object_xml":
            return metadata_tools.get_object_xml(**tool_input)
        case _:
            return {"error": f"Tool {tool_name} is not available to the Architect agent"}


class ArchitectAgent(BaseAgent):
    system_prompt_file = "architect.md"
    max_tokens = 8096

    def __init__(self) -> None:
        super().__init__(mcp_tools=_build_metadata_tools())
        self.model = get_settings().architect_model

    def design(
        self,
        work_item: WorkItem,
        summary: dict[str, Any],
    ) -> ArchitectureDesign:
        """
        Produce the architectural design. Uses extended thinking for complex analysis.
        Inspects the codebase via read-only MCP tools.
        """
        s = get_settings()
        prompt = f"""Design an X++ implementation for the following Dynamics 365 requirement.

## True Intent
{summary.get('true_intent', work_item.title)}

## Business Context
{summary.get('business_context', '')}

## Key Requirements
{chr(10).join('- ' + r for r in summary.get('key_requirements', []))}

## Functional Areas
{', '.join(summary.get('functional_areas', []))}

## Known/Suspected Objects
{', '.join(summary.get('affected_objects', []))}

## Ambiguities to Address
{chr(10).join('- ' + a for a in summary.get('ambiguities', []))}

---
Publisher prefix for all new objects: **{s.d365_publisher_name}**
Model name: **{s.d365_model_name}**

Use the available tools to search the existing codebase before proposing new objects.
Then return your complete architectural design as a JSON object."""

        text, tokens = self.run(
            prompt,
            tool_executor=_read_only_executor,
            use_extended_thinking=(summary.get("estimated_complexity", "Moderate") in ("Complex", "Very Complex")),
        )
        logger.info("Architect agent used %d tokens", tokens)

        try:
            raw: dict[str, Any] = self.extract_json(text)
        except ValueError:
            logger.warning("Could not parse Architect JSON response, using minimal design")
            raw = {
                "summary": text[:1000],
                "fit_gap": [],
                "objects_to_create": [],
                "objects_to_extend": [],
                "objects_to_modify": [],
                "implementation_steps": [],
                "test_scenarios": [],
                "risks": ["Could not parse full design — manual review required"],
                "approved": False,
            }

        return _parse_design(raw)


def _parse_design(raw: dict[str, Any]) -> ArchitectureDesign:
    fit_gap = [
        FitGapItem(
            requirement=f.get("requirement", ""),
            status=FitGapStatus(f.get("status", "Gap")),
            standard_feature=f.get("standard_feature", ""),
            gap_description=f.get("gap_description", ""),
            effort_estimate_days=float(f.get("effort_estimate_days", 0)),
            notes=f.get("notes", ""),
        )
        for f in raw.get("fit_gap", [])
    ]

    def parse_objects(lst: list[dict[str, Any]]) -> list[XppObject]:
        result = []
        for o in lst:
            try:
                result.append(
                    XppObject(
                        name=o.get("name", ""),
                        type=XppObjectType(o.get("type", "Class")),
                        description=o.get("description", ""),
                        fields=o.get("fields", []),
                        methods=o.get("methods", []),
                        extends=o.get("extends", ""),
                        implements=o.get("implements", []),
                        dependencies=o.get("dependencies", []),
                    )
                )
            except Exception as exc:
                logger.warning("Skipping malformed object in design: %s — %s", o, exc)
        return result

    return ArchitectureDesign(
        summary=raw.get("summary", ""),
        fit_gap=fit_gap,
        objects_to_create=parse_objects(raw.get("objects_to_create", [])),
        objects_to_extend=parse_objects(raw.get("objects_to_extend", [])),
        objects_to_modify=parse_objects(raw.get("objects_to_modify", [])),
        implementation_steps=raw.get("implementation_steps", []),
        test_scenarios=raw.get("test_scenarios", []),
        risks=raw.get("risks", []),
        approved=bool(raw.get("approved", False)),
    )
