"""Azure DevOps REST API client for reading work items and posting comments."""

import base64
from datetime import datetime
from typing import Any

import httpx
from tenacity import retry, stop_after_attempt, wait_exponential

from config import get_settings
from models import WorkItem, WorkItemComment, WorkItemType


class AzureDevOpsClient:
    def __init__(self) -> None:
        s = get_settings()
        self._org = s.azure_devops_org.rstrip("/")
        self._project = s.azure_devops_project
        pat = s.azure_devops_pat.get_secret_value()
        token = base64.b64encode(f":{pat}".encode()).decode()
        self._headers = {
            "Authorization": f"Basic {token}",
            "Content-Type": "application/json",
        }

    @property
    def _base(self) -> str:
        return f"{self._org}/{self._project}/_apis"

    @retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=2, max=10))
    async def get_work_item(self, work_item_id: int) -> WorkItem:
        url = f"{self._base}/wit/workitems/{work_item_id}"
        async with httpx.AsyncClient(timeout=30) as client:
            r = await client.get(url, headers=self._headers, params={"api-version": "7.1", "$expand": "all"})
            r.raise_for_status()
            data = r.json()

        fields: dict[str, Any] = data.get("fields", {})
        comments = await self._get_comments(work_item_id)

        return WorkItem(
            id=data["id"],
            title=fields.get("System.Title", ""),
            type=WorkItemType(fields.get("System.WorkItemType", "Task")),
            state=fields.get("System.State", ""),
            description=_strip_html(fields.get("System.Description", "")),
            acceptance_criteria=_strip_html(fields.get("Microsoft.VSTS.Common.AcceptanceCriteria", "")),
            priority=fields.get("Microsoft.VSTS.Common.Priority", 2),
            area_path=fields.get("System.AreaPath", ""),
            iteration_path=fields.get("System.IterationPath", ""),
            assigned_to=fields.get("System.AssignedTo", {}).get("displayName", ""),
            tags=[t.strip() for t in fields.get("System.Tags", "").split(";") if t.strip()],
            comments=comments,
        )

    async def _get_comments(self, work_item_id: int) -> list[WorkItemComment]:
        url = f"{self._base}/wit/workitems/{work_item_id}/comments"
        async with httpx.AsyncClient(timeout=30) as client:
            r = await client.get(url, headers=self._headers, params={"api-version": "7.1-preview.3"})
            if r.status_code != 200:
                return []
            data = r.json()

        return [
            WorkItemComment(
                id=c["id"],
                author=c.get("createdBy", {}).get("displayName", "Unknown"),
                text=_strip_html(c.get("text", "")),
                created_at=datetime.fromisoformat(c["createdDate"].replace("Z", "+00:00")),
            )
            for c in data.get("comments", [])
        ]

    @retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=2, max=10))
    async def add_comment(self, work_item_id: int, text: str) -> None:
        url = f"{self._base}/wit/workitems/{work_item_id}/comments"
        async with httpx.AsyncClient(timeout=30) as client:
            r = await client.post(
                url,
                headers=self._headers,
                json={"text": text},
                params={"api-version": "7.1-preview.3"},
            )
            r.raise_for_status()

    @retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=2, max=10))
    async def update_state(self, work_item_id: int, state: str) -> None:
        url = f"{self._base}/wit/workitems/{work_item_id}"
        patch = [{"op": "add", "path": "/fields/System.State", "value": state}]
        async with httpx.AsyncClient(timeout=30) as client:
            r = await client.patch(
                url,
                headers={**self._headers, "Content-Type": "application/json-patch+json"},
                json=patch,
                params={"api-version": "7.1"},
            )
            r.raise_for_status()

    @retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=2, max=10))
    async def list_work_items(self, wiql: str) -> list[int]:
        url = f"{self._base}/wit/wiql"
        async with httpx.AsyncClient(timeout=30) as client:
            r = await client.post(
                url,
                headers=self._headers,
                json={"query": wiql},
                params={"api-version": "7.1"},
            )
            r.raise_for_status()
            return [item["id"] for item in r.json().get("workItems", [])]


def _strip_html(html: str) -> str:
    """Naively strip HTML tags for plain-text consumption by agents."""
    import re

    text = re.sub(r"<br\s*/?>", "\n", html, flags=re.IGNORECASE)
    text = re.sub(r"</p>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"<[^>]+>", "", text)
    return text.strip()
