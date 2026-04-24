"""
Orchestrator — manages the full D365 development pipeline lifecycle.

Sequence:
  1. Summary Agent  → extract True Intent
  2. Architect Agent → Fit/Gap + Design
  3. User approval gate
  4. Developer Agent → implement + compile + deploy (self-healing)
  5. Tester Agent   → validate against live env (with fix loops)
  6. Close work item in Azure DevOps
"""

from __future__ import annotations

import logging
import time
from typing import Any, Callable

from rich.console import Console
from rich.markdown import Markdown
from rich.panel import Panel
from rich.prompt import Confirm, Prompt
from rich.table import Table

from agents.architect_agent import ArchitectAgent
from agents.developer_agent import DeveloperAgent
from agents.summary_agent import SummaryAgent
from agents.tester_agent import TesterAgent
from config import get_settings
from integrations import AzureDevOpsClient
from models import ArchitectureDesign, PipelineStage, PipelineState, WorkItem

logger = logging.getLogger(__name__)
console = Console()


class Orchestrator:
    """Central pipeline controller."""

    def __init__(
        self,
        on_stage_change: Callable[[PipelineStage, PipelineState], None] | None = None,
    ) -> None:
        self._summary = SummaryAgent()
        self._architect = ArchitectAgent()
        self._developer = DeveloperAgent()
        self._tester = TesterAgent()
        self._devops = AzureDevOpsClient()
        self._on_stage_change = on_stage_change or (lambda _s, _p: None)

    # ------------------------------------------------------------------
    # Public entry point
    # ------------------------------------------------------------------

    async def run(self, work_item_id: int, *, interactive: bool = True) -> PipelineState:
        """
        Execute the full pipeline for the given work item.
        Set interactive=False for CI/automated runs (auto-approve design).
        """
        s = get_settings()
        state = PipelineState(work_item_id=work_item_id)

        console.print(Panel(f"[bold cyan]D365 AI Pipeline[/] — Work Item #{work_item_id}", expand=False))

        # ---- Fetch work item ----
        state.advance(PipelineStage.SUMMARY)
        self._on_stage_change(state.stage, state)
        work_item = await self._devops.get_work_item(work_item_id)
        await self._devops.add_comment(work_item_id, "🤖 AI pipeline started — analyzing work item...")

        # ---- Stage 1: Summary ----
        console.print("\n[bold]Stage 1:[/] Summary Agent — extracting True Intent...")
        t0 = time.monotonic()
        summary = self._summary.summarize(work_item)
        work_item.true_intent = summary.get("true_intent", work_item.title)
        work_item.business_context = summary.get("business_context", "")
        work_item.functional_areas = summary.get("functional_areas", [])
        work_item.affected_objects = summary.get("affected_objects", [])
        _print_summary(summary)
        state.artifacts["summary"] = str(summary)
        console.print(f"[green]✓[/] Summary complete ({time.monotonic()-t0:.1f}s)")

        # ---- Stage 2: Architect ----
        state.advance(PipelineStage.ARCHITECT)
        self._on_stage_change(state.stage, state)
        console.print("\n[bold]Stage 2:[/] Architect Agent — Fit/Gap analysis...")
        t0 = time.monotonic()
        design = self._architect.design(work_item, summary)
        _print_design(design)
        state.artifacts["design"] = design.model_dump_json()
        console.print(f"[green]✓[/] Design complete ({time.monotonic()-t0:.1f}s)")

        # ---- Stage 3: User Approval Gate ----
        state.advance(PipelineStage.AWAITING_APPROVAL)
        self._on_stage_change(state.stage, state)
        if interactive:
            approved = await _approval_gate(design)
        else:
            approved = True
            console.print("[yellow]Non-interactive mode: auto-approving design[/]")

        if not approved:
            console.print("[red]Pipeline cancelled by user at design review.[/]")
            await self._devops.add_comment(work_item_id, "🚫 Pipeline cancelled — design rejected by user.")
            state.advance(PipelineStage.FAILED)
            return state

        design.approved = True
        await self._devops.add_comment(
            work_item_id,
            f"✅ Design approved. Starting development.\n\n**Summary:** {design.summary}\n\n**Effort estimate:** {design.total_effort_days:.1f} days",
        )

        # ---- Stage 4: Developer ----
        state.advance(PipelineStage.DEVELOP)
        self._on_stage_change(state.stage, state)
        console.print("\n[bold]Stage 4:[/] Developer Agent — implementing objects...")
        t0 = time.monotonic()
        dev_result = self._developer.implement(design)
        console.print(f"[green]✓[/] Implementation complete ({time.monotonic()-t0:.1f}s)")
        state.artifacts["dev_result"] = str(dev_result)

        if not dev_result.get("deployed"):
            console.print("[yellow]⚠ Deployment did not confirm success — check logs[/]")
            await self._devops.add_comment(work_item_id, f"⚠️ Implementation completed but deployment uncertain.\n```\n{dev_result.get('notes','')[:1000]}\n```")
        else:
            await self._devops.add_comment(work_item_id, f"🔨 Implementation deployed. Objects created: {dev_result.get('created_objects', [])}")

        # ---- Stage 5: Tester ----
        state.advance(PipelineStage.TEST)
        self._on_stage_change(state.stage, state)
        console.print("\n[bold]Stage 5:[/] Tester Agent — validating against live environment...")

        max_fix_cycles = s.max_test_retries
        all_passed = False

        for fix_attempt in range(max_fix_cycles):
            t0 = time.monotonic()
            test_results = self._tester.test(work_item, design, dev_result)
            state.test_results.extend(test_results)
            console.print(f"[green]✓[/] Test cycle {fix_attempt+1} complete ({time.monotonic()-t0:.1f}s)")

            failed = [r for r in test_results if not r.passed]
            if not failed:
                all_passed = True
                break

            # Feed failures back to Developer for a fix cycle
            if fix_attempt < max_fix_cycles - 1:
                console.print(f"[yellow]{len(failed)} test(s) failed — invoking Developer fix cycle {fix_attempt+2}...[/]")
                bug_summary = "\n".join(f"- {r.scenario}: {r.bug_description}" for r in failed)
                fix_prompt_addition = f"\n\n## Bug Reports from Tester\n{bug_summary}\n\nFix these issues and redeploy."
                design_copy = design.model_copy()
                design_copy.implementation_steps = [fix_prompt_addition]
                dev_result = self._developer.implement(design_copy)

        # ---- Stage 6: Complete or Fail ----
        if all_passed:
            state.advance(PipelineStage.COMPLETE)
            console.print("\n[bold green]✅ All tests passed! Pipeline complete.[/]")
            passed_count = sum(1 for r in state.test_results if r.passed)
            await self._devops.add_comment(
                work_item_id,
                f"✅ **All tests passed** ({passed_count}/{len(design.test_scenarios)} scenarios).\n\nWork item is ready for code review.",
            )
            await self._devops.update_state(work_item_id, "Resolved")
        else:
            state.advance(PipelineStage.FAILED)
            failed_scenarios = [r for r in state.test_results if not r.passed]
            bug_detail = "\n".join(
                f"- **{r.scenario}**: {r.bug_description}" for r in failed_scenarios
            )
            console.print(f"\n[bold red]❌ {len(failed_scenarios)} test scenario(s) failed after {max_fix_cycles} fix cycles.[/]")
            await self._devops.add_comment(
                work_item_id,
                f"❌ **Pipeline failed** — {len(failed_scenarios)} test scenario(s) did not pass after {max_fix_cycles} fix cycles.\n\n{bug_detail}\n\nManual intervention required.",
            )

        self._on_stage_change(state.stage, state)
        return state


# ------------------------------------------------------------------
# Rich UI helpers
# ------------------------------------------------------------------

def _print_summary(summary: dict[str, Any]) -> None:
    console.print(Panel(
        f"[bold]True Intent:[/] {summary.get('true_intent', '')}\n\n"
        f"[bold]Context:[/] {summary.get('business_context', '')}\n\n"
        f"[bold]Complexity:[/] {summary.get('estimated_complexity', 'Unknown')}  "
        f"[bold]Priority:[/] {summary.get('priority', 'Unknown')}",
        title="Work Item Summary",
        border_style="cyan",
    ))


def _print_design(design: ArchitectureDesign) -> None:
    console.print(Panel(design.summary, title="Architecture Design Summary", border_style="blue"))

    # Fit/Gap table
    if design.fit_gap:
        table = Table(title="Fit/Gap Analysis", show_header=True, header_style="bold")
        table.add_column("Requirement", style="dim", max_width=50)
        table.add_column("Status", justify="center")
        table.add_column("Effort (days)", justify="right")
        for item in design.fit_gap:
            colour = {"Fit": "green", "Config": "yellow", "Gap": "red", "ISV": "magenta"}.get(item.status, "white")
            table.add_row(item.requirement[:50], f"[{colour}]{item.status}[/]", f"{item.effort_estimate_days:.1f}")
        console.print(table)

    # Objects
    if design.objects_to_create:
        console.print(f"\n[bold]Objects to Create ({len(design.objects_to_create)}):[/]")
        for o in design.objects_to_create:
            console.print(f"  • [{o.type}] {o.name} — {o.description}")

    if design.objects_to_extend:
        console.print(f"\n[bold]Objects to Extend ({len(design.objects_to_extend)}):[/]")
        for o in design.objects_to_extend:
            console.print(f"  • [{o.type}] {o.name}")

    # Risks
    if design.risks:
        console.print("\n[bold yellow]Risks:[/]")
        for risk in design.risks:
            console.print(f"  ⚠ {risk}")

    # Effort
    console.print(f"\n[bold]Total estimated effort:[/] {design.total_effort_days:.1f} days")


async def _approval_gate(design: ArchitectureDesign) -> bool:
    """Interactive approval prompt for the architecture design."""
    console.print("\n" + "─" * 60)
    console.print("[bold yellow]⏸ APPROVAL REQUIRED[/]")
    console.print("Review the design above. The Developer Agent will proceed only after your approval.")
    console.print("─" * 60)

    while True:
        choice = Prompt.ask(
            "Proceed with this design?",
            choices=["yes", "no", "details"],
            default="yes",
        )
        if choice == "details":
            console.print("\n[bold]Implementation Steps:[/]")
            for step in design.implementation_steps:
                console.print(f"  {step}")
            console.print("\n[bold]Test Scenarios:[/]")
            for scenario in design.test_scenarios:
                console.print(f"  • {scenario}")
        elif choice == "yes":
            return True
        else:
            return False
