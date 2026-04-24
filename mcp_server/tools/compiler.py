"""Build and compile tools: MSBuild integration with self-healing error capture."""

import asyncio
import re
import time
from pathlib import Path

from config import get_settings
from models import CompileError, CompileResult


async def compile_model(model: str | None = None, full_build: bool = False) -> CompileResult:
    """Compile a D365 model via MSBuild and return structured results."""
    s = get_settings()
    model_name = model or s.d365_model_name
    msbuild = s.msbuild_path
    aot_root = Path(s.d365_aot_root)

    # Locate the model's descriptor .proj file
    proj_files = list(aot_root.rglob(f"{model_name}*.rnrproj"))
    if not proj_files:
        proj_files = list(aot_root.rglob(f"{model_name}*.proj"))

    if not proj_files:
        return CompileResult(
            success=False,
            attempt=1,
            errors=[CompileError(file="", line=0, column=0, code="PROJ001", message=f"No project file found for model {model_name} under {aot_root}")],
        )

    proj_file = proj_files[0]
    targets = "Build" if not full_build else "Rebuild"
    cmd = [
        msbuild,
        str(proj_file),
        f"/t:{targets}",
        "/p:BuildTasksDirectory=K:\\AosService\\PackagesLocalDirectory\\Plugins\\AxBuild\\",
        "/p:Configuration=Debug",
        "/flp:Verbosity=diagnostic",
        "/m",
    ]

    start = time.monotonic()
    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
        stdout_bytes, _ = await asyncio.wait_for(proc.communicate(), timeout=600)
        raw_output = stdout_bytes.decode(errors="replace")
        duration = time.monotonic() - start
        rc = proc.returncode or 0
    except FileNotFoundError:
        return CompileResult(
            success=False,
            attempt=1,
            errors=[CompileError(file="", line=0, column=0, code="BUILD001", message=f"MSBuild not found at: {msbuild}")],
        )
    except asyncio.TimeoutError:
        return CompileResult(
            success=False,
            attempt=1,
            duration_seconds=600,
            errors=[CompileError(file="", line=0, column=0, code="TIMEOUT", message="Build timed out after 10 minutes")],
        )

    errors = _parse_errors(raw_output)
    warnings = _parse_warnings(raw_output)

    return CompileResult(
        success=rc == 0 and not errors,
        attempt=1,
        errors=errors,
        warnings=warnings,
        duration_seconds=duration,
        raw_output=raw_output[-8000:],  # keep last 8 KB to avoid overwhelming context
    )


def _parse_errors(output: str) -> list[CompileError]:
    """Parse MSBuild / X++ compiler error lines."""
    errors: list[CompileError] = []
    # Pattern: path(line,col): error CODE: message
    pattern = re.compile(r"(.+?)\((\d+),(\d+)\)\s*:\s*error\s+(\w+)\s*:\s*(.+)")
    for line in output.splitlines():
        m = pattern.search(line)
        if m:
            errors.append(
                CompileError(
                    file=m.group(1).strip(),
                    line=int(m.group(2)),
                    column=int(m.group(3)),
                    code=m.group(4),
                    message=m.group(5).strip(),
                )
            )
    return errors


def _parse_warnings(output: str) -> list[str]:
    warnings: list[str] = []
    pattern = re.compile(r"warning\s+\w+\s*:\s*(.+)", re.IGNORECASE)
    for line in output.splitlines():
        m = pattern.search(line)
        if m:
            warnings.append(m.group(1).strip())
    return warnings


async def run_best_practices(model: str | None = None) -> dict[str, list[str]]:
    """Run the D365 Best Practices (BP) checker on the model."""
    s = get_settings()
    model_name = model or s.d365_model_name
    axbuild = Path(s.d365_aot_root) / "Plugins" / "AxBuild" / "AxBuild.exe"

    if not axbuild.exists():
        return {"errors": [], "warnings": [f"AxBuild not found at {axbuild}"]}

    cmd = [str(axbuild), "xppbp", f"--model={model_name}", "--xmlLog=BPLog.xml"]
    try:
        proc = await asyncio.create_subprocess_exec(*cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
        stdout_bytes, _ = await asyncio.wait_for(proc.communicate(), timeout=300)
        raw = stdout_bytes.decode(errors="replace")
    except (FileNotFoundError, asyncio.TimeoutError) as exc:
        return {"errors": [str(exc)], "warnings": []}

    bp_errors = [l for l in raw.splitlines() if "[Error]" in l]
    bp_warnings = [l for l in raw.splitlines() if "[Warning]" in l]
    return {"errors": bp_errors, "warnings": bp_warnings}


async def sync_database(model: str | None = None) -> dict[str, str]:
    """Run D365 database synchronization after schema changes."""
    s = get_settings()
    model_name = model or s.d365_model_name
    axbuild = Path(s.d365_aot_root) / "Plugins" / "AxBuild" / "AxBuild.exe"

    if not axbuild.exists():
        return {"success": "false", "error": f"AxBuild not found at {axbuild}"}

    cmd = [str(axbuild), "syncdb", f"--model={model_name}"]
    try:
        proc = await asyncio.create_subprocess_exec(*cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
        stdout_bytes, _ = await asyncio.wait_for(proc.communicate(), timeout=600)
        raw = stdout_bytes.decode(errors="replace")
        return {"success": str(proc.returncode == 0), "output": raw[-4000:]}
    except Exception as exc:
        return {"success": "false", "error": str(exc)}
