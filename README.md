# D365 AI Agents — Multi-Agent Pipeline for Dynamics 365 F&O

A production-grade **AI agent orchestration system** that automates the full development lifecycle for **Dynamics 365 Finance & Operations (X++)** requirements — from Azure DevOps work item to deployed, tested feature.

## Architecture

```
Azure DevOps Work Item
        │
        ▼
┌─────────────────────────────────────────────────────────┐
│                    ORCHESTRATOR                          │
│              (claude-opus-4-7)                           │
└──────┬──────────┬───────────┬──────────┬────────────────┘
       │          │           │          │
       ▼          ▼           ▼          ▼
  ┌─────────┐ ┌──────────┐ ┌────────┐ ┌──────────┐
  │ SUMMARY │ │ARCHITECT │ │  DEV   │ │  TESTER  │
  │  AGENT  │ │  AGENT   │ │ AGENT  │ │  AGENT   │
  │(haiku)  │ │ (opus)   │ │(sonnet)│ │(sonnet)  │
  └─────────┘ └──────────┘ └───┬────┘ └────┬─────┘
                               │           │
                    ┌──────────┴───────────┴─────┐
                    │      X++ MCP SERVER         │
                    │  ┌──────────┬───────────┐   │
                    │  │ Metadata │ Compiler  │   │
                    │  │  Tools   │  Tools    │   │
                    │  ├──────────┼───────────┤   │
                    │  │ Deployer │ Navigator │   │
                    │  │  Tools   │  Tools    │   │
                    │  └──────────┴───────────┘   │
                    └─────────────────────────────┘
                               │
                    ┌──────────┴──────────┐
                    │  D365 F&O Instance  │
                    │  (AOT / OData API)  │
                    └─────────────────────┘
```

## Agent Responsibilities

| Agent | Model | Role |
|-------|-------|------|
| **Summary** | claude-haiku-4-5 | Extracts "True Intent" from DevOps ticket |
| **Architect** | claude-opus-4-7 | Fit/Gap analysis, design, user approval gate |
| **Developer** | claude-sonnet-4-6 | X++ implementation with self-healing compile loop |
| **Tester** | claude-sonnet-4-6 | Live functional testing against real D365 environment |
| **Orchestrator** | claude-opus-4-7 | Lifecycle management, retry loops, DevOps updates |

## X++ MCP Server Tools

### Metadata Tools
- `create_table` — Create a new AOT table with fields
- `get_table` / `add_field_to_table` — Read/update table metadata
- `create_class` / `add_method_to_class` / `get_class_source` — Class management
- `create_form` / `add_control_to_form` — Form design
- `search_objects` / `get_object_xml` — Codebase exploration

### Compiler Tools
- `compile_model` — MSBuild compilation with structured error parsing
- `run_best_practices` — D365 BP checker
- `sync_database` — Post-schema-change DB sync

### Deployer Tools
- `deploy_to_unified_dev` — Local Unified Developer Experience
- `deploy_to_cloud_hosted` — Cloud-hosted environment via LCS
- `package_deployable_package` — Build deployable .zip for LCS

### Navigator Tools (Tester Agent)
- `ping_environment` — Connectivity check
- `create_record` / `get_record` / `update_record` — OData CRUD
- `run_action` — OData bound actions
- `verify_business_rule` — Assert field values (pass/fail)
- `check_blocking_message` — Test sales order compliance holds
- `create_certification_record` / `expire_certification` — Compliance scenarios
- `get_infolog_messages` — System message capture

## Pipeline Flow

```
Work Item → [Summary] → True Intent
         → [Architect] → Fit/Gap + Design
         → [USER APPROVAL GATE] ← interactive review
         → [Developer] → Create objects → Compile → Fix → Deploy
         → [Tester] → Test live env → Pass/Fail
                     ↕ (bug reports back to Developer for fix cycles)
         → [Close DevOps ticket]
```

## Setup

### Prerequisites
- Python 3.12+
- D365 F&O development environment (local dev box or cloud-hosted)
- Azure DevOps project with a PAT token
- Anthropic API key

### Installation

```bash
git clone <repo>
cd Dynamics365FO
cp .env.example .env
# Edit .env with your credentials
pip install -e .
```

### Configuration (`.env`)

```env
ANTHROPIC_API_KEY=sk-ant-...
AZURE_DEVOPS_ORG=https://dev.azure.com/your-org
AZURE_DEVOPS_PROJECT=YourProject
AZURE_DEVOPS_PAT=your-pat

D365_BASE_URL=https://your-env.sandbox.operations.dynamics.com
D365_TENANT_ID=your-tenant-id
D365_CLIENT_ID=your-app-id
D365_CLIENT_SECRET=your-secret

D365_MODEL_NAME=YourModel
D365_PUBLISHER_NAME=Contoso
```

## Usage

### Run the full pipeline

```bash
# Interactive (prompts for design approval)
d365-agents run 12345

# CI mode (auto-approve)
d365-agents run 12345 --no-approve
```

### Quick commands

```bash
# Preview work item analysis only
d365-agents summarize 12345

# Preview design without implementing
d365-agents design 12345

# Check D365 connectivity
d365-agents ping

# Start MCP server (stdio, for VS Code integration)
d365-agents server

# Start MCP server (SSE, for remote clients)
d365-agents server --transport sse
```

### VS Code MCP Integration

Add to your VS Code `settings.json`:

```json
{
  "mcp.servers": {
    "xpp-d365": {
      "command": "d365-mcp-server",
      "env": {
        "ANTHROPIC_API_KEY": "${env:ANTHROPIC_API_KEY}",
        "D365_BASE_URL": "${env:D365_BASE_URL}"
      }
    }
  }
}
```

## Key Design Decisions

### Why MCP?
The MCP server is the "hands" of the AI. Instead of having Claude generate raw XML (error-prone), the agents call structured tools that understand D365 metadata conventions, write correct XML, and invoke the right build tooling.

### Why Multiple Specialized Agents?
- **Summary** uses a fast/cheap model (Haiku) — just text extraction
- **Architect** uses Opus with extended thinking for complex design decisions
- **Developer** uses Sonnet — good at code generation, cost-effective for long loops
- **Tester** uses Sonnet — reliable at structured test execution

### Prompt Caching
All system prompts use `cache_control: {"type": "ephemeral"}` to cache the large prompt files across the multi-turn tool-use loops, significantly reducing costs.

### Self-Healing Compile Loop
The Developer Agent compiles, reads errors, fixes them, and recompiles — up to `MAX_COMPILE_RETRIES` times. Errors are parsed into structured `CompileError` objects so Claude can pinpoint exactly which file and line to fix.

### No Mocks in Tests
The Tester Agent connects to the actual live D365 environment via OData. It creates real records, triggers real business rules, and validates real system responses — then cleans up after itself.

## Project Structure

```
Dynamics365FO/
├── agents/
│   ├── base.py              # Claude API wrapper with tool-use loop + caching
│   ├── orchestrator.py      # Pipeline lifecycle manager
│   ├── summary_agent.py     # True Intent extractor
│   ├── architect_agent.py   # Fit/Gap + design (read-only codebase access)
│   ├── developer_agent.py   # X++ implementation + self-healing compile
│   └── tester_agent.py      # Live functional testing
├── mcp_server/
│   ├── server.py            # MCP server (stdio/SSE)
│   └── tools/
│       ├── metadata.py      # AOT object manipulation
│       ├── compiler.py      # MSBuild + AxBuild integration
│       ├── deployer.py      # Unified Dev + cloud deployment
│       └── fo_navigator.py  # Live D365 OData operations
├── integrations/
│   ├── azure_devops.py      # Azure DevOps REST client
│   └── d365_client.py       # D365 OData + Metadata API client
├── models/
│   ├── work_item.py         # DevOps work item model
│   ├── design.py            # Architecture design model
│   └── pipeline.py          # Pipeline state + results
├── prompts/
│   ├── summary.md           # Summary Agent system prompt
│   ├── architect.md         # Architect Agent system prompt
│   ├── developer.md         # Developer Agent system prompt
│   ├── tester.md            # Tester Agent system prompt
│   └── orchestrator.md      # Orchestrator system prompt
├── config/settings.py       # Pydantic settings (env vars)
├── main.py                  # CLI entry point (Typer)
└── pyproject.toml           # Project config + dependencies
```
