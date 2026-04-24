"""
F&O UI / OData navigator tools used by the Tester Agent.

Drives the live D365 environment like a Functional Consultant would:
opening forms, creating records, checking business rules, reading messages.
"""

import asyncio
from typing import Any

import httpx

from config import get_settings
from integrations import D365Client


_client: D365Client | None = None


def _d365() -> D365Client:
    global _client
    if _client is None:
        _client = D365Client()
    return _client


# ------------------------------------------------------------------
# Record operations (OData)
# ------------------------------------------------------------------

async def create_record(entity: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Create a record in the given D365 entity via OData POST."""
    try:
        result = await _d365().odata_post(entity, payload)
        return {"success": True, "record": result}
    except httpx.HTTPStatusError as exc:
        return {"success": False, "status_code": exc.response.status_code, "error": exc.response.text[:2000]}


async def get_record(entity: str, filter_expr: str, select: list[str] | None = None) -> dict[str, Any]:
    """Read records matching an OData filter expression."""
    params: dict[str, str] = {"$filter": filter_expr}
    if select:
        params["$select"] = ",".join(select)
    try:
        records = await _d365().odata_get(entity, params)
        return {"success": True, "count": len(records), "records": records}
    except httpx.HTTPStatusError as exc:
        return {"success": False, "error": exc.response.text[:2000]}


async def update_record(entity: str, key: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Update an existing record via OData PATCH."""
    try:
        await _d365().odata_patch(entity, key, payload)
        return {"success": True, "updated": key}
    except httpx.HTTPStatusError as exc:
        return {"success": False, "error": exc.response.text[:2000]}


async def delete_record(entity: str, key: str) -> dict[str, Any]:
    """Delete a record via OData DELETE."""
    try:
        await _d365().odata_delete(entity, key)
        return {"success": True, "deleted": key}
    except httpx.HTTPStatusError as exc:
        return {"success": False, "error": exc.response.text[:2000]}


async def run_action(entity: str, action: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    """Invoke an OData bound action (e.g., confirm, post, approve)."""
    try:
        result = await _d365().odata_action(entity, action, payload)
        return {"success": True, "result": result}
    except httpx.HTTPStatusError as exc:
        return {"success": False, "error": exc.response.text[:2000]}


# ------------------------------------------------------------------
# Business rule verification
# ------------------------------------------------------------------

async def verify_business_rule(
    entity: str,
    key: str,
    rule_field: str,
    expected_value: Any,
) -> dict[str, Any]:
    """
    Read a specific field from a record and assert it matches expected_value.
    Returns pass/fail with actual vs expected.
    """
    result = await get_record(entity, f"RecId eq {key}", select=[rule_field])
    if not result["success"]:
        return {"passed": False, "error": result.get("error", "Fetch failed")}
    records = result.get("records", [])
    if not records:
        return {"passed": False, "error": f"No record found with key {key} in {entity}"}
    actual = records[0].get(rule_field)
    passed = actual == expected_value
    return {
        "passed": passed,
        "field": rule_field,
        "expected": expected_value,
        "actual": actual,
        "entity": entity,
        "key": key,
    }


async def check_blocking_message(
    sales_order_entity: str = "SalesOrderHeaders",
    customer_field: str = "InvoiceCustomerAccountNumber",
    customer_id: str = "",
) -> dict[str, Any]:
    """
    Attempt to create a minimal sales order for a customer and capture
    any blocking validation messages (e.g., compliance holds).
    This simulates the Functional Consultant test: 'does the system block non-compliant customers?'
    """
    test_payload: dict[str, Any] = {
        customer_field: customer_id,
        "SalesOrderStatus": "Open",
        "CurrencyCode": "USD",
    }
    try:
        result = await _d365().odata_post(sales_order_entity, test_payload)
        return {
            "blocked": False,
            "message": "Order created without blocking — business rule may not be firing.",
            "record": result,
        }
    except httpx.HTTPStatusError as exc:
        error_body = exc.response.text
        is_blocked = exc.response.status_code in (400, 422) and "blocked" in error_body.lower()
        return {
            "blocked": is_blocked,
            "status_code": exc.response.status_code,
            "message": error_body[:2000],
        }


# ------------------------------------------------------------------
# Certification / compliance scenario helpers
# ------------------------------------------------------------------

async def create_certification_record(
    entity: str,
    customer_id: str,
    cert_type: str,
    expiration_date: str,
    status: str = "Active",
) -> dict[str, Any]:
    """Create a customer certification record and return the result."""
    payload = {
        "CustomerId": customer_id,
        "CertificationType": cert_type,
        "ExpirationDate": expiration_date,
        "Status": status,
    }
    return await create_record(entity, payload)


async def expire_certification(entity: str, cert_key: str) -> dict[str, Any]:
    """Mark a certification as expired to trigger compliance rules."""
    return await update_record(entity, cert_key, {"Status": "Expired"})


# ------------------------------------------------------------------
# Navigation / session health
# ------------------------------------------------------------------

async def ping_environment() -> dict[str, str]:
    """Check that the D365 environment is reachable and tokens are valid."""
    s = get_settings()
    base_url = s.d365_base_url
    if not base_url:
        return {"reachable": "false", "error": "D365_BASE_URL not configured"}
    try:
        result = await _d365().odata_get("Companies", {"$top": "1", "$select": "DataArea"})
        return {"reachable": "true", "sample_company": result[0].get("DataArea", "") if result else ""}
    except Exception as exc:
        return {"reachable": "false", "error": str(exc)}


async def get_infolog_messages(session_id: str | None = None) -> dict[str, Any]:
    """
    Retrieve infolog / system messages from the last operation.
    Uses the SysInfologMessages data entity if available.
    """
    params: dict[str, str] = {"$top": "50", "$orderby": "CreatedDateTime desc"}
    if session_id:
        params["$filter"] = f"SessionId eq '{session_id}'"
    try:
        messages = await _d365().odata_get("SysInfologMessages", params)
        return {"success": True, "messages": messages}
    except Exception as exc:
        return {"success": False, "error": str(exc), "messages": []}
