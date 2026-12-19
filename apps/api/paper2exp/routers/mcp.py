from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response
from sqlalchemy.orm import Session

from ..db import SessionLocal
from ..deps import CurrentUser, CurrentWriteUser, DbDep, ensure_project_access, get_current_user
from ..errors import AppError
from ..models import AuditLog, Run, ToolCall
from ..schemas import MCPServerInfo, MCPTokenIn, MCPTokenOut
from ..security import COOKIE_CSRF, create_mcp_token, decode_token
from ..services import queue
from ..mcp.registry import (
    REGISTRY,
    STAGE_TOOLS,
    allowed_for_stage,
    invoke_tool,
    server_infos,
)


router = APIRouter(tags=["mcp"])


def _rpc_error(req_id: Any, code: int, message: str, data: Any | None = None) -> dict[str, Any]:
    error: dict[str, Any] = {"code": code, "message": message}
    if data is not None:
        error["data"] = data
    return {"jsonrpc": "2.0", "id": req_id, "error": error}


def _rpc_result(req_id: Any, result: Any) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def _authenticate_mcp(request: Request, db: Session) -> tuple[Any | None, dict[str, Any] | None, str | None, str | None]:
    mcp_token = request.headers.get("x-mcp-token", "").strip()
    if mcp_token:
        claims = decode_token(mcp_token, "mcp")
        run = db.get(Run, claims.get("run_id"))
        if not run:
            raise AppError("E_AUTH", "MCP 令牌对应的 Run 不存在", 401)
        return None, claims, run.id, str(claims.get("stage") or "")
    # fall back to browser session / user bearer token
    user = get_current_user(request, db)
    token = request.cookies.get("p2e_token", "")
    if token and not request.headers.get("authorization"):
        cookie_csrf = request.cookies.get(COOKIE_CSRF, "")
        header_csrf = request.headers.get("x-csrf-token", "")
        if not cookie_csrf or cookie_csrf != header_csrf:
            raise AppError("E_PERM", "MCP cookie 调用需要 X-CSRF-Token 双提交校验", 403)
    return user, None, None, None


@router.get("/mcp/servers", response_model=list[MCPServerInfo])
def list_mcp_servers(user: CurrentUser) -> list[MCPServerInfo]:
    return [MCPServerInfo.model_validate(item) for item in server_infos()]


@router.get("/mcp/permissions")
def mcp_permissions(user: CurrentUser) -> dict[str, Any]:
    return {
        "stage_tools": STAGE_TOOLS,
        "servers": server_infos(),
        "note": "按阶段签发 15 分钟 MCP 令牌；未列出的工具一律拒绝并计入 tool_calls 审计。",
    }


@router.post("/runs/{run_id}/mcp-token", response_model=MCPTokenOut)
def issue_mcp_token(run_id: str, payload: MCPTokenIn, user: CurrentWriteUser, db: DbDep) -> MCPTokenOut:
    run = db.get(Run, run_id)
    if not run:
        raise AppError("E_NOT_FOUND", "Run 不存在", 404)
    ensure_project_access(db, run.project_id, user)
    stage = payload.stage.upper()
    if stage not in STAGE_TOOLS and stage not in {"S0", "S7", "G1", "G2"}:
        raise AppError("E_INVALID_ARGS", f"未知阶段：{stage}", 400)
    allowed = allowed_for_stage(stage) if stage in STAGE_TOOLS else {}
    token = create_mcp_token(run.id, stage)
    db.add(AuditLog(actor_type="user", actor_id=user.id, project_id=run.project_id, action="mcp.token.issue", resource=run.id, detail={"stage": stage, "allowed": allowed}))
    db.commit()
    return MCPTokenOut(token=token, expires_in=900, run_id=run.id, stage=stage, allowed=allowed)


def _record_denied(db: Session, *, run_id: str | None, server: str, tool_name: str, stage: str | None, reason: str) -> None:
    try:
        db.add(
            ToolCall(
                run_id=run_id,
                server=server,
                tool=tool_name,
                status="denied",
                ms=0,
                error=reason[:1000],
            )
        )
        db.commit()
    except Exception:
        db.rollback()


@router.post("/mcp/{server}")
async def mcp_rpc(server: str, request: Request):
    try:
        payload = await request.json()
    except Exception:
        return JSONResponse(status_code=400, content=_rpc_error(None, -32700, "Parse error"))
    if not isinstance(payload, dict):
        return JSONResponse(status_code=400, content=_rpc_error(None, -32600, "Invalid Request"))
    req_id = payload.get("id")
    method = payload.get("method")
    params = payload.get("params") if isinstance(payload.get("params"), dict) else {}
    if payload.get("jsonrpc") not in {"2.0", None} or not isinstance(method, str):
        return JSONResponse(status_code=400, content=_rpc_error(req_id, -32600, "Invalid Request"))
    db = SessionLocal()
    try:
        try:
            user, claims, token_run_id, stage = _authenticate_mcp(request, db)
        except AppError as exc:
            return JSONResponse(status_code=exc.status_code, content=_rpc_error(req_id, -32001, exc.message))
        if server not in {s["id"] for s in server_infos()}:
            return JSONResponse(status_code=404, content=_rpc_error(req_id, -32601, f"未知 MCP Server: {server}"))
        if method.startswith("notifications/"):
            return Response(status_code=202)
        if method == "initialize":
            return JSONResponse(
                content=_rpc_result(
                    req_id,
                    {
                        "protocolVersion": "2025-03-26",
                        "capabilities": {"tools": {"listChanged": False}},
                        "serverInfo": {
                            "name": server,
                            "version": next(s["version"] for s in server_infos() if s["id"] == server),
                        },
                    },
                )
            )
        if method == "ping":
            return JSONResponse(content=_rpc_result(req_id, {}))
        if method == "tools/list":
            specs = [
                spec
                for (sid, _), spec in REGISTRY.items()
                if sid == server
                and (not claims or spec.name in STAGE_TOOLS.get(stage or "", {}).get(server, []))
            ]
            return JSONResponse(
                content=_rpc_result(
                    req_id,
                    {
                        "tools": [
                            {
                                "name": spec.name,
                                "description": spec.description,
                                "inputSchema": spec.input_schema,
                            }
                            for spec in specs
                        ]
                    },
                )
            )
        if method == "tools/call":
            tool_name = params.get("name")
            arguments = params.get("arguments") if isinstance(params.get("arguments"), dict) else {}
            if not isinstance(tool_name, str):
                return JSONResponse(content=_rpc_error(req_id, -32602, "tools/call 需要 name"))
            spec = REGISTRY.get((server, tool_name))
            if not spec:
                return JSONResponse(status_code=404, content=_rpc_error(req_id, -32601, f"工具不存在：{tool_name}"))
            if claims:
                allowed = STAGE_TOOLS.get(stage or "", {}).get(server, [])
                if tool_name not in allowed:
                    reason = f"阶段 {stage} 的工具白名单禁止 {server}/{tool_name}"
                    _record_denied(db, run_id=token_run_id, server=server, tool_name=tool_name, stage=stage, reason=reason)
                    return JSONResponse(status_code=403, content=_rpc_error(req_id, -32003, reason, {"code": "E_PERM"}))
            # run_id is implicit for agent tokens, but some tool schemas also allow it as an argument.
            call_args = dict(arguments)
            if claims:
                if call_args.get("run_id") and call_args["run_id"] != token_run_id:
                    _record_denied(db, run_id=token_run_id, server=server, tool_name=tool_name, stage=stage, reason="run_id 与 MCP 令牌不一致")
                    return JSONResponse(status_code=403, content=_rpc_error(req_id, -32003, "run_id 与 MCP 令牌不一致", {"code": "E_PERM"}))
                call_args.pop("run_id", None)
            outcome = invoke_tool(
                db,
                server=server,
                tool_name=tool_name,
                arguments=call_args,
                user=user,
                token_claims=claims,
                run_id=token_run_id,
                stage=stage,
            )
            if outcome.get("ok"):
                result = outcome["result"]
                return JSONResponse(
                    content=_rpc_result(
                        req_id,
                        {
                            "content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False)[:30000]}],
                            "structuredContent": result,
                            "isError": False,
                        },
                    )
                )
            error = outcome.get("error") or {"code": "E_INTERNAL", "message": "工具执行失败"}
            return JSONResponse(
                content=_rpc_result(
                    req_id,
                    {
                        "content": [{"type": "text", "text": json.dumps({"error": error}, ensure_ascii=False)}],
                        "structuredContent": {"error": error},
                        "isError": True,
                    },
                )
            )
        return JSONResponse(content=_rpc_error(req_id, -32601, f"未知方法：{method}"))
    finally:
        db.close()
