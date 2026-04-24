"""Deployment tools: push compiled artifacts to Unified Dev Experience or cloud-hosted env."""

import asyncio
from pathlib import Path

import httpx

from config import get_settings


async def deploy_to_unified_dev() -> dict[str, str]:
    """
    Deploy the current model to the local Unified Developer Experience.
    Triggers an IIS reset + AxBuild deploy sequence on the local dev box.
    """
    s = get_settings()
    model_name = s.d365_model_name
    axbuild = Path(s.d365_aot_root) / "Plugins" / "AxBuild" / "AxBuild.exe"

    if not axbuild.exists():
        return {"success": "false", "message": f"AxBuild.exe not found at {axbuild}. Are you on the dev box?"}

    steps = [
        ([str(axbuild), "deploy", f"--model={model_name}", "--environment=Local"], "Deploy model"),
        (["iisreset"], "Restart IIS"),
    ]

    for cmd, label in steps:
        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
            )
            stdout_bytes, _ = await asyncio.wait_for(proc.communicate(), timeout=300)
            if proc.returncode != 0:
                return {
                    "success": "false",
                    "step": label,
                    "output": stdout_bytes.decode(errors="replace")[-3000:],
                }
        except Exception as exc:
            return {"success": "false", "step": label, "error": str(exc)}

    return {"success": "true", "message": f"Model {model_name} deployed to local Unified Dev Experience."}


async def deploy_to_cloud_hosted(environment_url: str | None = None) -> dict[str, str]:
    """
    Trigger a deployment to a cloud-hosted D365 environment via LCS Deployment API.
    Requires the environment to be a Tier 2+ sandbox with API access configured.
    """
    s = get_settings()
    env_url = environment_url or s.d365_base_url

    # LCS deployment would be triggered here via the LCS API.
    # Requires: LCS project ID, environment ID, deployable package.
    # This is a placeholder for the real LCS REST call.
    deploy_url = f"{env_url}/api/environment/deploy"
    headers = {"Content-Type": "application/json"}
    payload = {
        "modelName": s.d365_model_name,
        "publisherName": s.d365_publisher_name,
    }

    try:
        async with httpx.AsyncClient(timeout=60) as client:
            r = await client.post(deploy_url, headers=headers, json=payload)
            if r.status_code == 200:
                return {"success": "true", "message": "Cloud deployment triggered.", "response": r.text[:2000]}
            return {"success": "false", "status_code": str(r.status_code), "response": r.text[:2000]}
    except httpx.ConnectError:
        return {
            "success": "false",
            "message": f"Cannot reach {env_url}. Ensure VPN/network access to the cloud-hosted environment.",
        }


async def package_deployable_package(output_path: str | None = None) -> dict[str, str]:
    """
    Create a deployable package (.zip) from the compiled model for LCS upload.
    """
    s = get_settings()
    model_name = s.d365_model_name
    out = output_path or f"/tmp/{model_name}_deployable.zip"
    axbuild = Path(s.d365_aot_root) / "Plugins" / "AxBuild" / "AxBuild.exe"

    if not axbuild.exists():
        return {"success": "false", "error": f"AxBuild.exe not found at {axbuild}"}

    cmd = [str(axbuild), "createpackage", f"--model={model_name}", f"--output={out}"]
    try:
        proc = await asyncio.create_subprocess_exec(*cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
        stdout_bytes, _ = await asyncio.wait_for(proc.communicate(), timeout=600)
        raw = stdout_bytes.decode(errors="replace")
        return {
            "success": str(proc.returncode == 0),
            "package_path": out,
            "output": raw[-3000:],
        }
    except Exception as exc:
        return {"success": "false", "error": str(exc)}
