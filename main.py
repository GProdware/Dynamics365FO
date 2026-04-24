"""
D365 AI Agents CLI — entry point for running the multi-agent pipeline.

Usage:
  d365-agents run 12345               # Run pipeline for work item #12345
  d365-agents run 12345 --no-approve  # Auto-approve design (CI mode)
  d365-agents server                  # Start the X++ MCP server (stdio)
  d365-agents ping                    # Verify D365 environment connectivity
"""

import asyncio
import logging
import sys
from typing import Optional

import typer
from dotenv import load_dotenv
from rich.console import Console
from rich.logging import RichHandler

load_dotenv()

app = typer.Typer(help="D365 F&O AI Agent Pipeline", add_completion=False)
console = Console()

logging.basicConfig(
    level=logging.WARNING,
    format="%(message)s",
    handlers=[RichHandler(console=console, rich_tracebacks=True)],
)
logger = logging.getLogger("d365_agents")


@app.command()
def run(
    work_item_id: int = typer.Argument(..., help="Azure DevOps work item ID"),
    no_approve: bool = typer.Option(False, "--no-approve", help="Skip interactive design approval (CI mode)"),
    verbose: bool = typer.Option(False, "--verbose", "-v", help="Enable verbose logging"),
) -> None:
    """Run the full AI pipeline for a DevOps work item."""
    if verbose:
        logging.getLogger().setLevel(logging.DEBUG)

    from agents import Orchestrator

    orchestrator = Orchestrator()

    async def _run() -> None:
        state = await orchestrator.run(work_item_id, interactive=not no_approve)
        if state.stage.value == "complete":
            console.print(f"\n[bold green]Pipeline completed successfully for work item #{work_item_id}[/]")
        else:
            console.print(f"\n[bold red]Pipeline ended with status: {state.stage}[/]")
            raise typer.Exit(code=1)

    asyncio.run(_run())


@app.command()
def server(
    transport: Optional[str] = typer.Option(None, "--transport", help="Transport: stdio or sse"),
) -> None:
    """Start the X++ MCP server."""
    if transport:
        import os
        os.environ["MCP_TRANSPORT"] = transport

    console.print("[bold]Starting X++ MCP Server...[/]")
    from mcp_server.server import main as server_main
    server_main()


@app.command()
def ping() -> None:
    """Verify D365 environment connectivity and authentication."""
    from mcp_server.tools.fo_navigator import ping_environment

    async def _ping() -> None:
        result = await ping_environment()
        if result.get("reachable") == "true":
            console.print(f"[green]✓ Environment reachable[/] — Company: {result.get('sample_company', 'N/A')}")
        else:
            console.print(f"[red]✗ Environment not reachable:[/] {result.get('error', 'Unknown error')}")
            raise typer.Exit(code=1)

    asyncio.run(_ping())


@app.command()
def summarize(
    work_item_id: int = typer.Argument(..., help="Azure DevOps work item ID"),
) -> None:
    """Run only the Summary Agent on a work item (quick preview)."""
    from agents.summary_agent import SummaryAgent
    from integrations import AzureDevOpsClient

    async def _run() -> None:
        devops = AzureDevOpsClient()
        agent = SummaryAgent()
        work_item = await devops.get_work_item(work_item_id)
        result = agent.summarize(work_item)
        import json
        console.print_json(json.dumps(result, indent=2))

    asyncio.run(_run())


@app.command()
def design(
    work_item_id: int = typer.Argument(..., help="Azure DevOps work item ID"),
) -> None:
    """Run Summary + Architect agents only (design preview without implementing)."""
    from agents.architect_agent import ArchitectAgent
    from agents.summary_agent import SummaryAgent
    from integrations import AzureDevOpsClient

    async def _run() -> None:
        devops = AzureDevOpsClient()
        summary_agent = SummaryAgent()
        architect_agent = ArchitectAgent()

        console.print(f"Fetching work item #{work_item_id}...")
        work_item = await devops.get_work_item(work_item_id)

        console.print("Running Summary Agent...")
        summary = summary_agent.summarize(work_item)

        console.print("Running Architect Agent...")
        architecture = architect_agent.design(work_item, summary)

        import json
        console.print_json(architecture.model_dump_json(indent=2))

    asyncio.run(_run())


if __name__ == "__main__":
    app()
