"""MCP server (Streamable HTTP, JSON responses) so customers' agents (Claude, Cursor, VS Code, Copilot)
can use reviews and findings. Authenticates with an organization API key (Bearer acf_...);
every tool runs through the same permission checks and row-level security as the REST API."""

from __future__ import annotations

import json
import uuid
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response

from acf.api.deps import OrgDep, SettingsDep
from acf.api.routers import reviews, workspaces
from acf.errors import ProblemError

router = APIRouter(tags=["mcp"])
PROTOCOL = "2025-06-18"

TOOLS: list[dict[str, Any]] = [
    {
        "name": "list_projects",
        "description": "List projects in the organization.",
        "inputSchema": {"type": "object", "properties": {"q": {"type": "string"}}},
    },
    {
        "name": "list_reviews",
        "description": "List product reviews of a project, newest first.",
        "inputSchema": {"type": "object", "properties": {"project_id": {"type": "string"}}, "required": ["project_id"]},
    },
    {
        "name": "get_review",
        "description": "Get a review: scores per area, summary, coverage, recommended architecture.",
        "inputSchema": {"type": "object", "properties": {"review_id": {"type": "string"}}, "required": ["review_id"]},
    },
    {
        "name": "list_findings",
        "description": "Findings of a review, most severe first. Filter by area, severity or status.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "review_id": {"type": "string"},
                "area": {"type": "string"},
                "severity": {"type": "string"},
                "status": {"type": "string"},
            },
            "required": ["review_id"],
        },
    },
    {
        "name": "start_review",
        "description": "Start a new review of all sources of a project. Read-only analysis; changes nothing in the customer's systems.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_id": {"type": "string"},
                "product_stage": {"type": "string", "enum": ["idea", "early", "growth", "mature", "unknown"]},
                "target_cloud": {"type": "string", "enum": ["aws", "azure", "gcp", "undecided"]},
            },
            "required": ["project_id"],
        },
    },
    {
        "name": "update_finding_status",
        "description": "Accept, dismiss (reason required), mark fixed or reopen a finding.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "finding_id": {"type": "string"},
                "status": {"type": "string", "enum": ["open", "accepted", "dismissed", "fixed"]},
                "reason": {"type": "string"},
            },
            "required": ["finding_id", "status"],
        },
    },
]


def _dump(obj: Any) -> Any:
    if hasattr(obj, "model_dump"):
        return obj.model_dump(mode="json")
    if isinstance(obj, list):
        return [_dump(o) for o in obj]
    return obj


async def _call(name: str, a: dict[str, Any], ctx: OrgDep) -> Any:
    if name == "list_projects":
        return await workspaces.list_projects(
            ctx, workspace_id=None, cursor=None, limit=200, include_archived=False, q=a.get("q")
        )
    if name == "list_reviews":
        return await reviews.list_reviews(uuid.UUID(a["project_id"]), ctx, cursor=None, limit=20)
    if name == "get_review":
        return await reviews.get_review(uuid.UUID(a["review_id"]), ctx)
    if name == "list_findings":
        return await reviews.list_findings(
            uuid.UUID(a["review_id"]), ctx, area=a.get("area"), severity=a.get("severity"), status=a.get("status")
        )
    if name == "start_review":
        body = reviews.ReviewIn(
            product_stage=a.get("product_stage", "unknown"), target_cloud=a.get("target_cloud", "undecided")
        )
        return await reviews.start_review(uuid.UUID(a["project_id"]), body, ctx)
    if name == "update_finding_status":
        return await reviews.update_finding(
            uuid.UUID(a["finding_id"]), reviews.FindingPatch(status=a["status"], reason=a.get("reason")), ctx
        )
    raise KeyError(name)


def _rpc(id_: Any, result: Any = None, error: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": id_, **({"error": error} if error else {"result": result})}


@router.post("/mcp")
async def mcp(request: Request, ctx: OrgDep, settings: SettingsDep) -> Response:
    try:
        msg = await request.json()
    except ValueError:
        return JSONResponse(_rpc(None, error={"code": -32700, "message": "Parse error"}), status_code=400)
    if isinstance(msg, list) or not isinstance(msg, dict):
        return JSONResponse(_rpc(None, error={"code": -32600, "message": "Batches are not supported"}), status_code=400)
    method, id_, params = msg.get("method"), msg.get("id"), msg.get("params") or {}
    if id_ is None:  # notification (e.g. notifications/initialized)
        return Response(status_code=202)
    if method == "initialize":
        return JSONResponse(
            _rpc(
                id_,
                {
                    "protocolVersion": PROTOCOL,
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {"name": "agentic-cloud-factory", "version": "0.2.0"},
                    "instructions": f"Tools for {settings.brand_name}: product reviews and findings.",
                },
            )
        )
    if method == "ping":
        return JSONResponse(_rpc(id_, {}))
    if method == "tools/list":
        return JSONResponse(_rpc(id_, {"tools": TOOLS}))
    if method == "tools/call":
        name, args = params.get("name"), params.get("arguments") or {}
        try:
            out = _dump(await _call(name, args, ctx))
            return JSONResponse(
                _rpc(
                    id_,
                    {
                        "content": [{"type": "text", "text": json.dumps(out, default=str)}],
                        "structuredContent": out if isinstance(out, dict) else {"items": out},
                    },
                )
            )
        except KeyError:
            return JSONResponse(
                _rpc(id_, error={"code": -32602, "message": f"Unknown tool or missing argument: {name}"})
            )
        except (ValueError, TypeError) as exc:
            return JSONResponse(
                _rpc(id_, {"content": [{"type": "text", "text": f"Invalid arguments: {exc}"}], "isError": True})
            )
        except ProblemError as exc:
            return JSONResponse(
                _rpc(id_, {"content": [{"type": "text", "text": f"{exc.title}: {exc.detail or ''}"}], "isError": True})
            )
    return JSONResponse(_rpc(id_, error={"code": -32601, "message": f"Method not found: {method}"}))
