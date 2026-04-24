"""Developer Agent — implements the approved design using the X++ MCP server."""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

from agents.base import BaseAgent
from config import get_settings
from mcp_server.tools import compiler as compiler_tools
from mcp_server.tools import deployer as deployer_tools
from mcp_server.tools import metadata as metadata_tools
from models import ArchitectureDesign, CompileResult

logger = logging.getLogger(__name__)


def _build_developer_tools() -> list[dict[str, Any]]:
    return [
        {
            "name": "create_table",
            "description": "Create a new X++ table in the AOT",
            "input_schema": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "label": {"type": "string"},
                    "fields": {"type": "array", "items": {"type": "object"}},
                    "primary_index": {"type": "string"},
                    "model": {"type": "string"},
                    "description": {"type": "string"},
                },
                "required": ["name", "label", "fields"],
            },
        },
        {
            "name": "get_table",
            "description": "Read existing table metadata",
            "input_schema": {"type": "object", "properties": {"name": {"type": "string"}, "model": {"type": "string"}}, "required": ["name"]},
        },
        {
            "name": "add_field_to_table",
            "description": "Add a field to an existing table",
            "input_schema": {
                "type": "object",
                "properties": {
                    "table_name": {"type": "string"},
                    "field_name": {"type": "string"},
                    "edt": {"type": "string"},
                    "label": {"type": "string"},
                    "mandatory": {"type": "boolean"},
                    "model": {"type": "string"},
                },
                "required": ["table_name", "field_name", "edt"],
            },
        },
        {
            "name": "create_class",
            "description": "Create a new X++ class",
            "input_schema": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "extends": {"type": "string"},
                    "implements": {"type": "array", "items": {"type": "string"}},
                    "methods": {"type": "array", "items": {"type": "object"}},
                    "model": {"type": "string"},
                    "abstract": {"type": "boolean"},
                    "final": {"type": "boolean"},
                },
                "required": ["name"],
            },
        },
        {
            "name": "add_method_to_class",
            "description": "Add a method to an existing X++ class",
            "input_schema": {
                "type": "object",
                "properties": {
                    "class_name": {"type": "string"},
                    "method_name": {"type": "string"},
                    "source": {"type": "string"},
                    "model": {"type": "string"},
                },
                "required": ["class_name", "method_name", "source"],
            },
        },
        {
            "name": "get_class_source",
            "description": "Read all method sources from a class",
            "input_schema": {"type": "object", "properties": {"class_name": {"type": "string"}, "model": {"type": "string"}}, "required": ["class_name"]},
        },
        {
            "name": "create_form",
            "description": "Create a new X++ form",
            "input_schema": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "label": {"type": "string"},
                    "data_sources": {"type": "array", "items": {"type": "object"}},
                    "model": {"type": "string"},
                },
                "required": ["name", "label"],
            },
        },
        {
            "name": "add_control_to_form",
            "description": "Add a control to a form",
            "input_schema": {
                "type": "object",
                "properties": {
                    "form_name": {"type": "string"},
                    "control_type": {"type": "string"},
                    "control_name": {"type": "string"},
                    "data_source": {"type": "string"},
                    "data_field": {"type": "string"},
                    "model": {"type": "string"},
                },
                "required": ["form_name", "control_type", "control_name"],
            },
        },
        {
            "name": "search_objects",
            "description": "Search AOT for existing objects",
            "input_schema": {"type": "object", "properties": {"object_type": {"type": "string"}, "name_pattern": {"type": "string"}, "model": {"type": "string"}}},
        },
        {
            "name": "get_object_xml",
            "description": "Return the raw XML of any AOT object",
            "input_schema": {
                "type": "object",
                "properties": {"object_type": {"type": "string"}, "name": {"type": "string"}, "model": {"type": "string"}},
                "required": ["object_type", "name"],
            },
        },
        {
            "name": "compile_model",
            "description": "Compile the D365 model — returns errors and warnings",
            "input_schema": {"type": "object", "properties": {"model": {"type": "string"}, "full_build": {"type": "boolean"}}},
        },
        {
            "name": "run_best_practices",
            "description": "Run D365 Best Practices checker",
            "input_schema": {"type": "object", "properties": {"model": {"type": "string"}}},
        },
        {
            "name": "sync_database",
            "description": "Synchronize the database after schema changes",
            "input_schema": {"type": "object", "properties": {"model": {"type": "string"}}},
        },
        {
            "name": "deploy_to_unified_dev",
            "description": "Deploy compiled model to local Unified Dev Experience",
            "input_schema": {"type": "object", "properties": {}},
        },
        {
            "name": "deploy_to_cloud_hosted",
            "description": "Deploy to cloud-hosted D365 environment",
            "input_schema": {"type": "object", "properties": {"environment_url": {"type": "string"}}},
        },
    ]


def _developer_executor(tool_name: str, tool_input: dict[str, Any]) -> Any:
    """Synchronous wrapper around async tool calls for the developer agent loop."""
    match tool_name:
        # Metadata (sync)
        case "create_table":
            return metadata_tools.create_table(**tool_input)
        case "get_table":
            return metadata_tools.get_table(**tool_input)
        case "add_field_to_table":
            return metadata_tools.add_field_to_table(**tool_input)
        case "create_class":
            return metadata_tools.create_class(**tool_input)
        case "add_method_to_class":
            return metadata_tools.add_method_to_class(**tool_input)
        case "get_class_source":
            return metadata_tools.get_class_source(**tool_input)
        case "create_form":
            return metadata_tools.create_form(**tool_input)
        case "add_control_to_form":
            return metadata_tools.add_control_to_form(**tool_input)
        case "search_objects":
            return metadata_tools.search_objects(**tool_input)
        case "get_object_xml":
            return metadata_tools.get_object_xml(**tool_input)
        # Async tools — run in a new event loop
        case "compile_model":
            return asyncio.run(compiler_tools.compile_model(**tool_input))
        case "run_best_practices":
            return asyncio.run(compiler_tools.run_best_practices(**tool_input))
        case "sync_database":
            return asyncio.run(compiler_tools.sync_database(**tool_input))
        case "deploy_to_unified_dev":
            return asyncio.run(deployer_tools.deploy_to_unified_dev())
        case "deploy_to_cloud_hosted":
            return asyncio.run(deployer_tools.deploy_to_cloud_hosted(**tool_input))
        case _:
            return {"error": f"Unknown developer tool: {tool_name}"}


class DeveloperAgent(BaseAgent):
    system_prompt_file = "developer.md"
    max_tokens = 16384  # code generation needs more tokens

    def __init__(self) -> None:
        super().__init__(mcp_tools=_build_developer_tools())
        self.model = get_settings().developer_model

    def implement(self, design: ArchitectureDesign) -> dict[str, Any]:
        """
        Implement the approved design. Returns a summary of created objects
        and the final compile/deploy status.
        """
        s = get_settings()

        steps_text = "\n".join(f"{i+1}. {step}" for i, step in enumerate(design.implementation_steps))
        objects_text = "\n".join(
            f"- **{o.type}** `{o.name}`: {o.description}" for o in design.objects_to_create + design.objects_to_extend
        )

        prompt = f"""Implement the following approved Dynamics 365 design.

## Design Summary
{design.summary}

## Objects to Create
{objects_text}

## Implementation Steps (follow in order)
{steps_text}

## Publisher / Model
- Publisher prefix: {s.d365_publisher_name}
- Model: {s.d365_model_name}
- Max compile retries: {s.max_compile_retries}

## Instructions
1. Implement each object exactly as described.
2. After creating all objects, call compile_model.
3. If there are compile errors, fix them and recompile (up to {s.max_compile_retries} times).
4. After a clean compile, call sync_database if any tables were created.
5. Run run_best_practices and fix any errors.
6. Call deploy_to_unified_dev to deploy.
7. Return a JSON summary: {{"created_objects": [...], "compile_attempts": N, "deployed": true/false, "notes": "..."}}"""

        text, tokens = self.run(prompt, tool_executor=_developer_executor)
        logger.info("Developer agent used %d tokens", tokens)

        try:
            result: dict[str, Any] = self.extract_json(text)
        except ValueError:
            result = {
                "created_objects": [o.name for o in design.objects_to_create + design.objects_to_extend],
                "compile_attempts": "unknown",
                "deployed": False,
                "notes": text[:2000],
            }

        return result
