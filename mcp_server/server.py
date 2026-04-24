"""
X++ MCP Server — bridges Claude agents to Dynamics 365 F&O.

Registers tools across four categories:
  • metadata  — AOT object create/read/update
  • compiler  — MSBuild compile + BP check + DB sync
  • deployer  — Unified Dev / cloud-hosted deployment
  • navigator — Live F&O OData operations & business-rule verification

Transport: stdio (default) or SSE, controlled by MCP_TRANSPORT env var.
"""

import asyncio
import json
import logging
from typing import Any

from mcp.server import Server
from mcp.server.models import InitializationOptions
from mcp.server.stdio import stdio_server
from mcp.types import (
    CallToolRequest,
    CallToolResult,
    ListToolsRequest,
    ListToolsResult,
    TextContent,
    Tool,
)

from config import get_settings
from mcp_server.tools import compiler, deployer, fo_navigator, metadata

logger = logging.getLogger(__name__)
server = Server("xpp-mcp-server")


# ------------------------------------------------------------------
# Tool registry
# ------------------------------------------------------------------

TOOLS: list[Tool] = [
    # ---- Metadata ----
    Tool(
        name="create_table",
        description="Create a new X++ table in the AOT with the given fields.",
        inputSchema={
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "Table name (PascalCase, no spaces)"},
                "label": {"type": "string", "description": "Display label for the table"},
                "fields": {
                    "type": "array",
                    "description": "List of field definitions",
                    "items": {
                        "type": "object",
                        "properties": {
                            "name": {"type": "string"},
                            "edt": {"type": "string", "description": "Extended Data Type name"},
                            "label": {"type": "string"},
                            "mandatory": {"type": "boolean"},
                            "edt_type": {"type": "string", "description": "AxTableField type suffix, e.g. String, Int64"},
                        },
                        "required": ["name", "edt"],
                    },
                },
                "primary_index": {"type": "string", "default": "RecId"},
                "model": {"type": "string", "description": "Model name (defaults to D365_MODEL_NAME)"},
                "description": {"type": "string"},
            },
            "required": ["name", "label", "fields"],
        },
    ),
    Tool(
        name="get_table",
        description="Read existing X++ table metadata (fields, indexes) from the AOT.",
        inputSchema={
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "model": {"type": "string"},
            },
            "required": ["name"],
        },
    ),
    Tool(
        name="add_field_to_table",
        description="Add a new field to an existing X++ table.",
        inputSchema={
            "type": "object",
            "properties": {
                "table_name": {"type": "string"},
                "field_name": {"type": "string"},
                "edt": {"type": "string"},
                "label": {"type": "string"},
                "mandatory": {"type": "boolean", "default": False},
                "model": {"type": "string"},
            },
            "required": ["table_name", "field_name", "edt"],
        },
    ),
    Tool(
        name="create_class",
        description="Create a new X++ class with optional base class, interfaces, and method stubs.",
        inputSchema={
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "extends": {"type": "string"},
                "implements": {"type": "array", "items": {"type": "string"}},
                "methods": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "name": {"type": "string"},
                            "visibility": {"type": "string", "enum": ["public", "protected", "private"]},
                            "return_type": {"type": "string"},
                            "params": {"type": "string"},
                            "body": {"type": "string"},
                        },
                        "required": ["name"],
                    },
                },
                "model": {"type": "string"},
                "abstract": {"type": "boolean", "default": False},
                "final": {"type": "boolean", "default": False},
            },
            "required": ["name"],
        },
    ),
    Tool(
        name="add_method_to_class",
        description="Add a method (with full X++ source) to an existing class.",
        inputSchema={
            "type": "object",
            "properties": {
                "class_name": {"type": "string"},
                "method_name": {"type": "string"},
                "source": {"type": "string", "description": "Complete X++ method source code"},
                "model": {"type": "string"},
            },
            "required": ["class_name", "method_name", "source"],
        },
    ),
    Tool(
        name="get_class_source",
        description="Read all method sources from an existing X++ class.",
        inputSchema={
            "type": "object",
            "properties": {
                "class_name": {"type": "string"},
                "model": {"type": "string"},
            },
            "required": ["class_name"],
        },
    ),
    Tool(
        name="create_form",
        description="Create a new X++ form with data sources.",
        inputSchema={
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "label": {"type": "string"},
                "data_sources": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "name": {"type": "string"},
                            "table": {"type": "string"},
                            "allow_create": {"type": "string", "enum": ["Yes", "No"]},
                            "allow_delete": {"type": "string", "enum": ["Yes", "No"]},
                            "allow_edit": {"type": "string", "enum": ["Yes", "No"]},
                        },
                        "required": ["name", "table"],
                    },
                },
                "model": {"type": "string"},
            },
            "required": ["name", "label"],
        },
    ),
    Tool(
        name="add_control_to_form",
        description="Add a UI control (Grid, StringEdit, Button, etc.) to an existing form.",
        inputSchema={
            "type": "object",
            "properties": {
                "form_name": {"type": "string"},
                "control_type": {"type": "string", "description": "e.g. Grid, StringEdit, Int64Edit, ComboBox, Button"},
                "control_name": {"type": "string"},
                "data_source": {"type": "string"},
                "data_field": {"type": "string"},
                "model": {"type": "string"},
            },
            "required": ["form_name", "control_type", "control_name"],
        },
    ),
    Tool(
        name="search_objects",
        description="Search AOT for objects by type and/or name pattern.",
        inputSchema={
            "type": "object",
            "properties": {
                "object_type": {"type": "string", "description": "e.g. Table, Class, Form (leave empty to search all)"},
                "name_pattern": {"type": "string"},
                "model": {"type": "string"},
            },
        },
    ),
    Tool(
        name="get_object_xml",
        description="Return the raw XML of any AOT object for inspection.",
        inputSchema={
            "type": "object",
            "properties": {
                "object_type": {"type": "string"},
                "name": {"type": "string"},
                "model": {"type": "string"},
            },
            "required": ["object_type", "name"],
        },
    ),
    # ---- Compiler ----
    Tool(
        name="compile_model",
        description="Compile the D365 model via MSBuild. Returns errors and warnings.",
        inputSchema={
            "type": "object",
            "properties": {
                "model": {"type": "string"},
                "full_build": {"type": "boolean", "default": False, "description": "Rebuild (clean) vs incremental build"},
            },
        },
    ),
    Tool(
        name="run_best_practices",
        description="Run the D365 Best Practices (BP) checker on the model.",
        inputSchema={
            "type": "object",
            "properties": {"model": {"type": "string"}},
        },
    ),
    Tool(
        name="sync_database",
        description="Synchronize the D365 database after table/field changes.",
        inputSchema={
            "type": "object",
            "properties": {"model": {"type": "string"}},
        },
    ),
    # ---- Deployer ----
    Tool(
        name="deploy_to_unified_dev",
        description="Deploy the compiled model to the local Unified Developer Experience.",
        inputSchema={"type": "object", "properties": {}},
    ),
    Tool(
        name="deploy_to_cloud_hosted",
        description="Trigger deployment to a cloud-hosted D365 environment.",
        inputSchema={
            "type": "object",
            "properties": {"environment_url": {"type": "string"}},
        },
    ),
    Tool(
        name="package_deployable_package",
        description="Build a deployable .zip package for LCS upload.",
        inputSchema={
            "type": "object",
            "properties": {"output_path": {"type": "string"}},
        },
    ),
    # ---- F&O Navigator ----
    Tool(
        name="ping_environment",
        description="Check that the D365 environment is reachable and authentication is working.",
        inputSchema={"type": "object", "properties": {}},
    ),
    Tool(
        name="create_record",
        description="Create a record in a D365 entity via OData.",
        inputSchema={
            "type": "object",
            "properties": {
                "entity": {"type": "string", "description": "OData entity set name, e.g. Customers"},
                "payload": {"type": "object"},
            },
            "required": ["entity", "payload"],
        },
    ),
    Tool(
        name="get_record",
        description="Read records matching an OData $filter expression.",
        inputSchema={
            "type": "object",
            "properties": {
                "entity": {"type": "string"},
                "filter_expr": {"type": "string", "description": "OData $filter value"},
                "select": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["entity", "filter_expr"],
        },
    ),
    Tool(
        name="update_record",
        description="Update an existing D365 record via OData PATCH.",
        inputSchema={
            "type": "object",
            "properties": {
                "entity": {"type": "string"},
                "key": {"type": "string", "description": "OData entity key"},
                "payload": {"type": "object"},
            },
            "required": ["entity", "key", "payload"],
        },
    ),
    Tool(
        name="run_action",
        description="Invoke an OData bound action on a D365 entity (e.g., post, confirm, approve).",
        inputSchema={
            "type": "object",
            "properties": {
                "entity": {"type": "string"},
                "action": {"type": "string"},
                "payload": {"type": "object"},
            },
            "required": ["entity", "action"],
        },
    ),
    Tool(
        name="verify_business_rule",
        description="Assert that a specific field on a D365 record matches an expected value (pass/fail).",
        inputSchema={
            "type": "object",
            "properties": {
                "entity": {"type": "string"},
                "key": {"type": "string"},
                "rule_field": {"type": "string"},
                "expected_value": {"description": "Expected field value"},
            },
            "required": ["entity", "key", "rule_field", "expected_value"],
        },
    ),
    Tool(
        name="check_blocking_message",
        description="Attempt a sales order creation for a customer and check if the system blocks it (compliance test).",
        inputSchema={
            "type": "object",
            "properties": {
                "customer_id": {"type": "string"},
                "sales_order_entity": {"type": "string", "default": "SalesOrderHeaders"},
                "customer_field": {"type": "string", "default": "InvoiceCustomerAccountNumber"},
            },
            "required": ["customer_id"],
        },
    ),
    Tool(
        name="create_certification_record",
        description="Create a customer certification record with type, expiration, and status.",
        inputSchema={
            "type": "object",
            "properties": {
                "entity": {"type": "string"},
                "customer_id": {"type": "string"},
                "cert_type": {"type": "string"},
                "expiration_date": {"type": "string", "description": "ISO 8601 date"},
                "status": {"type": "string", "default": "Active"},
            },
            "required": ["entity", "customer_id", "cert_type", "expiration_date"],
        },
    ),
    Tool(
        name="expire_certification",
        description="Mark a certification record as Expired to trigger compliance business rules.",
        inputSchema={
            "type": "object",
            "properties": {
                "entity": {"type": "string"},
                "cert_key": {"type": "string"},
            },
            "required": ["entity", "cert_key"],
        },
    ),
    Tool(
        name="get_infolog_messages",
        description="Retrieve D365 infolog/system messages from the last operation.",
        inputSchema={
            "type": "object",
            "properties": {"session_id": {"type": "string"}},
        },
    ),
]


# ------------------------------------------------------------------
# Handlers
# ------------------------------------------------------------------

@server.list_tools()
async def handle_list_tools(request: ListToolsRequest) -> ListToolsResult:
    return ListToolsResult(tools=TOOLS)


@server.call_tool()
async def handle_call_tool(request: CallToolRequest) -> CallToolResult:
    name = request.params.name
    args: dict[str, Any] = request.params.arguments or {}

    try:
        result = await _dispatch(name, args)
        return CallToolResult(content=[TextContent(type="text", text=json.dumps(result, default=str, indent=2))])
    except Exception as exc:
        logger.exception("Tool %s failed", name)
        return CallToolResult(
            isError=True,
            content=[TextContent(type="text", text=f"Error in {name}: {exc}")],
        )


async def _dispatch(name: str, args: dict[str, Any]) -> Any:  # noqa: PLR0912
    match name:
        # Metadata
        case "create_table":
            return metadata.create_table(**args)
        case "get_table":
            return metadata.get_table(**args)
        case "add_field_to_table":
            return metadata.add_field_to_table(**args)
        case "create_class":
            return metadata.create_class(**args)
        case "add_method_to_class":
            return metadata.add_method_to_class(**args)
        case "get_class_source":
            return metadata.get_class_source(**args)
        case "create_form":
            return metadata.create_form(**args)
        case "add_control_to_form":
            return metadata.add_control_to_form(**args)
        case "search_objects":
            return metadata.search_objects(**args)
        case "get_object_xml":
            return metadata.get_object_xml(**args)
        # Compiler
        case "compile_model":
            return await compiler.compile_model(**args)
        case "run_best_practices":
            return await compiler.run_best_practices(**args)
        case "sync_database":
            return await compiler.sync_database(**args)
        # Deployer
        case "deploy_to_unified_dev":
            return await deployer.deploy_to_unified_dev()
        case "deploy_to_cloud_hosted":
            return await deployer.deploy_to_cloud_hosted(**args)
        case "package_deployable_package":
            return await deployer.package_deployable_package(**args)
        # Navigator
        case "ping_environment":
            return await fo_navigator.ping_environment()
        case "create_record":
            return await fo_navigator.create_record(**args)
        case "get_record":
            return await fo_navigator.get_record(**args)
        case "update_record":
            return await fo_navigator.update_record(**args)
        case "run_action":
            return await fo_navigator.run_action(**args)
        case "verify_business_rule":
            return await fo_navigator.verify_business_rule(**args)
        case "check_blocking_message":
            return await fo_navigator.check_blocking_message(**args)
        case "create_certification_record":
            return await fo_navigator.create_certification_record(**args)
        case "expire_certification":
            return await fo_navigator.expire_certification(**args)
        case "get_infolog_messages":
            return await fo_navigator.get_infolog_messages(**args)
        case _:
            raise ValueError(f"Unknown tool: {name}")


# ------------------------------------------------------------------
# Entry point
# ------------------------------------------------------------------

async def _run_stdio() -> None:
    async with stdio_server() as (read_stream, write_stream):
        init_options = InitializationOptions(
            server_name="xpp-mcp-server",
            server_version="0.1.0",
            capabilities=server.get_capabilities(
                notification_options=None,
                experimental_capabilities={},
            ),
        )
        await server.run(read_stream, write_stream, init_options)


def main() -> None:
    s = get_settings()
    if s.mcp_transport == "sse":
        from mcp.server.sse import SseServerTransport
        from starlette.applications import Starlette
        from starlette.routing import Route
        import uvicorn

        transport = SseServerTransport("/messages")

        async def handle_sse(scope: Any, receive: Any, send: Any) -> None:
            async with transport.connect_sse(scope, receive, send) as streams:
                init_options = InitializationOptions(
                    server_name="xpp-mcp-server",
                    server_version="0.1.0",
                    capabilities=server.get_capabilities(notification_options=None, experimental_capabilities={}),
                )
                await server.run(streams[0], streams[1], init_options)

        app = Starlette(routes=[Route("/sse", endpoint=handle_sse)])
        uvicorn.run(app, host=s.mcp_sse_host, port=s.mcp_sse_port)
    else:
        asyncio.run(_run_stdio())


if __name__ == "__main__":
    main()
