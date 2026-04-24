"""D365 F&O client — OAuth2 token acquisition + OData & metadata helpers."""

import time
from typing import Any

import httpx
from tenacity import retry, stop_after_attempt, wait_exponential

from config import get_settings


class D365Client:
    """Thin async client for D365 F&O OData and Metadata APIs."""

    def __init__(self) -> None:
        s = get_settings()
        self._base_url = s.d365_base_url.rstrip("/")
        self._tenant_id = s.d365_tenant_id
        self._client_id = s.d365_client_id
        self._client_secret = s.d365_client_secret.get_secret_value()
        self._token: str = ""
        self._token_expiry: float = 0.0

    # ------------------------------------------------------------------
    # Auth
    # ------------------------------------------------------------------

    async def _ensure_token(self) -> None:
        if time.time() < self._token_expiry - 60:
            return
        url = f"https://login.microsoftonline.com/{self._tenant_id}/oauth2/token"
        async with httpx.AsyncClient(timeout=30) as client:
            r = await client.post(
                url,
                data={
                    "grant_type": "client_credentials",
                    "client_id": self._client_id,
                    "client_secret": self._client_secret,
                    "resource": self._base_url,
                },
            )
            r.raise_for_status()
            body = r.json()
        self._token = body["access_token"]
        self._token_expiry = time.time() + int(body.get("expires_in", 3600))

    @property
    def _auth_headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._token}", "Content-Type": "application/json"}

    # ------------------------------------------------------------------
    # OData CRUD
    # ------------------------------------------------------------------

    @retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=2, max=10))
    async def odata_get(self, entity: str, params: dict[str, str] | None = None) -> list[dict[str, Any]]:
        await self._ensure_token()
        url = f"{self._base_url}/data/{entity}"
        async with httpx.AsyncClient(timeout=60) as client:
            r = await client.get(url, headers=self._auth_headers, params=params or {})
            r.raise_for_status()
            return r.json().get("value", [])

    @retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=2, max=10))
    async def odata_post(self, entity: str, payload: dict[str, Any]) -> dict[str, Any]:
        await self._ensure_token()
        url = f"{self._base_url}/data/{entity}"
        async with httpx.AsyncClient(timeout=60) as client:
            r = await client.post(url, headers=self._auth_headers, json=payload)
            r.raise_for_status()
            return r.json()

    @retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=2, max=10))
    async def odata_patch(self, entity: str, key: str, payload: dict[str, Any]) -> None:
        await self._ensure_token()
        url = f"{self._base_url}/data/{entity}({key})"
        async with httpx.AsyncClient(timeout=60) as client:
            r = await client.patch(url, headers=self._auth_headers, json=payload)
            r.raise_for_status()

    @retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=2, max=10))
    async def odata_delete(self, entity: str, key: str) -> None:
        await self._ensure_token()
        url = f"{self._base_url}/data/{entity}({key})"
        async with httpx.AsyncClient(timeout=60) as client:
            r = await client.delete(url, headers=self._auth_headers)
            r.raise_for_status()

    @retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=2, max=10))
    async def odata_action(self, entity: str, action: str, payload: dict[str, Any] | None = None) -> Any:
        await self._ensure_token()
        url = f"{self._base_url}/data/{entity}/{action}"
        async with httpx.AsyncClient(timeout=60) as client:
            r = await client.post(url, headers=self._auth_headers, json=payload or {})
            r.raise_for_status()
            return r.json() if r.content else None

    # ------------------------------------------------------------------
    # Metadata API (D365 Metadata endpoint)
    # ------------------------------------------------------------------

    @retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=2, max=10))
    async def metadata_get(self, object_type: str, name: str) -> dict[str, Any]:
        await self._ensure_token()
        url = f"{self._base_url}/api/metadata/{object_type}(Name='{name}')"
        async with httpx.AsyncClient(timeout=30) as client:
            r = await client.get(url, headers=self._auth_headers)
            r.raise_for_status()
            return r.json()

    @retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=2, max=10))
    async def metadata_list(self, object_type: str, model: str | None = None) -> list[dict[str, Any]]:
        await self._ensure_token()
        url = f"{self._base_url}/api/metadata/{object_type}"
        params = {"$filter": f"ModelName eq '{model}'"} if model else {}
        async with httpx.AsyncClient(timeout=30) as client:
            r = await client.get(url, headers=self._auth_headers, params=params)
            r.raise_for_status()
            return r.json().get("value", [])

    # ------------------------------------------------------------------
    # Business Event helpers
    # ------------------------------------------------------------------

    async def trigger_batch_job(self, class_name: str, parameters: dict[str, Any] | None = None) -> str:
        """Schedule a SysOperation batch job by class name and return the batch job ID."""
        result = await self.odata_action(
            "BatchJobs",
            "Microsoft.Dynamics.DataEntities.ScheduleBatchJob",
            {"ClassName": class_name, "Parameters": parameters or {}},
        )
        return result.get("value", "")
