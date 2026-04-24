"""Tester Agent — functional consultant that validates against the live D365 environment."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from agents.base import BaseAgent
from config import get_settings
from mcp_server.tools import fo_navigator
from models import ArchitectureDesign, TestResult, TestStep, WorkItem

logger = logging.getLogger(__name__)


def _build_tester_tools() -> list[dict[str, Any]]:
    return [
        {
            "name": "ping_environment",
            "description": "Check D365 environment connectivity",
            "input_schema": {"type": "object", "properties": {}},
        },
        {
            "name": "create_record",
            "description": "Create a record in a D365 entity via OData",
            "input_schema": {
                "type": "object",
                "properties": {
                    "entity": {"type": "string"},
                    "payload": {"type": "object"},
                },
                "required": ["entity", "payload"],
            },
        },
        {
            "name": "get_record",
            "description": "Read records matching an OData $filter expression",
            "input_schema": {
                "type": "object",
                "properties": {
                    "entity": {"type": "string"},
                    "filter_expr": {"type": "string"},
                    "select": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["entity", "filter_expr"],
            },
        },
        {
            "name": "update_record",
            "description": "Update a D365 record via OData PATCH",
            "input_schema": {
                "type": "object",
                "properties": {
                    "entity": {"type": "string"},
                    "key": {"type": "string"},
                    "payload": {"type": "object"},
                },
                "required": ["entity", "key", "payload"],
            },
        },
        {
            "name": "run_action",
            "description": "Invoke an OData bound action",
            "input_schema": {
                "type": "object",
                "properties": {
                    "entity": {"type": "string"},
                    "action": {"type": "string"},
                    "payload": {"type": "object"},
                },
                "required": ["entity", "action"],
            },
        },
        {
            "name": "verify_business_rule",
            "description": "Assert a field value on a D365 record equals expected (pass/fail)",
            "input_schema": {
                "type": "object",
                "properties": {
                    "entity": {"type": "string"},
                    "key": {"type": "string"},
                    "rule_field": {"type": "string"},
                    "expected_value": {},
                },
                "required": ["entity", "key", "rule_field", "expected_value"],
            },
        },
        {
            "name": "check_blocking_message",
            "description": "Test if sales order creation is blocked for a customer",
            "input_schema": {
                "type": "object",
                "properties": {
                    "customer_id": {"type": "string"},
                    "sales_order_entity": {"type": "string"},
                    "customer_field": {"type": "string"},
                },
                "required": ["customer_id"],
            },
        },
        {
            "name": "create_certification_record",
            "description": "Create a customer certification record",
            "input_schema": {
                "type": "object",
                "properties": {
                    "entity": {"type": "string"},
                    "customer_id": {"type": "string"},
                    "cert_type": {"type": "string"},
                    "expiration_date": {"type": "string"},
                    "status": {"type": "string"},
                },
                "required": ["entity", "customer_id", "cert_type", "expiration_date"],
            },
        },
        {
            "name": "expire_certification",
            "description": "Mark a certification as Expired",
            "input_schema": {
                "type": "object",
                "properties": {"entity": {"type": "string"}, "cert_key": {"type": "string"}},
                "required": ["entity", "cert_key"],
            },
        },
        {
            "name": "get_infolog_messages",
            "description": "Retrieve infolog messages from the last D365 operation",
            "input_schema": {
                "type": "object",
                "properties": {"session_id": {"type": "string"}},
            },
        },
    ]


def _tester_executor(tool_name: str, tool_input: dict[str, Any]) -> Any:
    """Synchronous wrapper for async F&O navigator tools."""
    match tool_name:
        case "ping_environment":
            return asyncio.run(fo_navigator.ping_environment())
        case "create_record":
            return asyncio.run(fo_navigator.create_record(**tool_input))
        case "get_record":
            return asyncio.run(fo_navigator.get_record(**tool_input))
        case "update_record":
            return asyncio.run(fo_navigator.update_record(**tool_input))
        case "run_action":
            return asyncio.run(fo_navigator.run_action(**tool_input))
        case "verify_business_rule":
            return asyncio.run(fo_navigator.verify_business_rule(**tool_input))
        case "check_blocking_message":
            return asyncio.run(fo_navigator.check_blocking_message(**tool_input))
        case "create_certification_record":
            return asyncio.run(fo_navigator.create_certification_record(**tool_input))
        case "expire_certification":
            return asyncio.run(fo_navigator.expire_certification(**tool_input))
        case "get_infolog_messages":
            return asyncio.run(fo_navigator.get_infolog_messages(**tool_input))
        case _:
            return {"error": f"Unknown tester tool: {tool_name}"}


class TesterAgent(BaseAgent):
    system_prompt_file = "tester.md"
    max_tokens = 8096

    def __init__(self) -> None:
        super().__init__(mcp_tools=_build_tester_tools())
        self.model = get_settings().tester_model

    def test(
        self,
        work_item: WorkItem,
        design: ArchitectureDesign,
        developer_result: dict[str, Any],
    ) -> list[TestResult]:
        """
        Execute all test scenarios from the design against the live environment.
        Returns structured TestResult objects.
        """
        scenarios_text = "\n".join(f"{i+1}. {s}" for i, s in enumerate(design.test_scenarios))
        objects_text = ", ".join(str(developer_result.get("created_objects", [])))

        prompt = f"""Test the following Dynamics 365 implementation against the live environment.

## True Intent
{work_item.true_intent or work_item.title}

## Created/Extended Objects
{objects_text}

## Test Scenarios to Execute (all must pass)
{scenarios_text}

## Instructions
1. Start with ping_environment to verify connectivity.
2. Execute each scenario in order.
3. Create real test data — no mocks.
4. Clean up all test data after each scenario.
5. Return a JSON array of test results following your format instructions."""

        text, tokens = self.run(prompt, tool_executor=_tester_executor)
        logger.info("Tester agent used %d tokens", tokens)

        try:
            raw_results: list[dict[str, Any]] = self.extract_json(text)
            if isinstance(raw_results, dict):
                raw_results = [raw_results]
        except ValueError:
            return [
                TestResult(
                    scenario="All test scenarios",
                    passed=False,
                    attempt=1,
                    bug_description=f"Could not parse test results: {text[:1000]}",
                )
            ]

        return [_parse_test_result(r) for r in raw_results]


def _parse_test_result(raw: dict[str, Any]) -> TestResult:
    steps = [
        TestStep(
            description=s.get("description", ""),
            action=s.get("action", ""),
            expected=s.get("expected", ""),
            actual=s.get("actual", ""),
            passed=bool(s.get("passed", False)),
            error=s.get("error", ""),
        )
        for s in raw.get("steps", [])
    ]
    return TestResult(
        scenario=raw.get("scenario", "Unknown"),
        passed=bool(raw.get("passed", False)),
        attempt=raw.get("attempt", 1),
        steps=steps,
        bug_description=raw.get("bug_description", ""),
        logs=raw.get("logs", []),
    )
