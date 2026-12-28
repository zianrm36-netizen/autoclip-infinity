"""Dependency-free MCP stdio transport for the read-only AUTOCLIP adapter.

The host application must construct this server with an authenticated AdapterContext
and narrowly scoped Drive/Bridge providers. No identity or credentials are accepted
from tool arguments or model messages.
"""
from __future__ import annotations

import json
import sys
from typing import Any, TextIO

from .readonly import AdapterContext, AdapterError, ReadOnlyAutoClipAdapter


PROTOCOL_VERSION = "2024-11-05"
SERVER_INFO = {"name": "autoclip-infinity-readonly", "version": "0.1.0"}

TOOLS = [
    {
        "name": "list_drive_inputs",
        "description": "List eligible video metadata from the configured AUTOCLIP INPUT folder. Read-only.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "get_job_status",
        "description": "Get sanitized status metadata for a job the authenticated user may access.",
        "inputSchema": {
            "type": "object",
            "properties": {"job_id": {"type": "string", "minLength": 1, "maxLength": 100}},
            "required": ["job_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "list_job_results",
        "description": "List metadata for final artifacts under the exact configured OUTPUT job folder. No download URLs.",
        "inputSchema": {
            "type": "object",
            "properties": {"job_id": {"type": "string", "minLength": 1, "maxLength": 100}},
            "required": ["job_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "get_job_report",
        "description": "Get a redacted report for an accessible job, or report not_ready.",
        "inputSchema": {
            "type": "object",
            "properties": {"job_id": {"type": "string", "minLength": 1, "maxLength": 100}},
            "required": ["job_id"],
            "additionalProperties": False,
        },
    },
]


class MCPStdioServer:
    def __init__(self, adapter: ReadOnlyAutoClipAdapter, context: AdapterContext):
        if not isinstance(adapter, ReadOnlyAutoClipAdapter):
            raise TypeError("read_only_adapter_required")
        if (not isinstance(context, AdapterContext) or
                not isinstance(context.user_id, str) or not context.user_id.strip()):
            raise ValueError("trusted_authenticated_context_required")
        self._adapter = adapter
        self._context = context

    def _tool_call(self, params: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(params, dict):
            raise AdapterError("invalid_arguments")
        name = params.get("name")
        arguments = params.get("arguments", {})
        if not isinstance(arguments, dict):
            raise AdapterError("invalid_arguments")
        if name == "list_drive_inputs":
            if arguments:
                raise AdapterError("invalid_arguments")
            result = self._adapter.list_drive_inputs(self._context)
        elif name in {"get_job_status", "list_job_results", "get_job_report"}:
            if set(arguments) != {"job_id"} or not isinstance(arguments.get("job_id"), str):
                raise AdapterError("invalid_arguments")
            job_id = arguments["job_id"]
            if name == "get_job_status":
                result = self._adapter.get_job_status(self._context, job_id)
            elif name == "list_job_results":
                result = self._adapter.list_job_results(self._context, job_id)
            else:
                result = self._adapter.get_job_report(self._context, job_id)
        else:
            raise AdapterError("unknown_tool")
        return {
            "content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False, separators=(",", ":"))}],
            "isError": False,
        }

    def handle(self, message: dict[str, Any]) -> dict[str, Any] | None:
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
            return {"jsonrpc": "2.0", "id": message.get("id") if isinstance(message, dict) else None,
                    "error": {"code": -32600, "message": "invalid_request"}}
        method = message.get("method")
        request_id = message.get("id")
        is_notification = "id" not in message
        if is_notification:
            # Notifications never receive a response. Only standard lifecycle
            # notifications are accepted; unknown notifications are ignored.
            return None
        if method == "initialize":
            params = message.get("params") or {}
            if not isinstance(params, dict):
                return {"jsonrpc": "2.0", "id": request_id,
                        "error": {"code": -32602, "message": "invalid_params"}}
            requested = params.get("protocolVersion", PROTOCOL_VERSION)
            version = requested if requested == PROTOCOL_VERSION else PROTOCOL_VERSION
            return {"jsonrpc": "2.0", "id": request_id, "result": {
                "protocolVersion": version,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": SERVER_INFO,
            }}
        if method == "ping":
            return {"jsonrpc": "2.0", "id": request_id, "result": {}}
        if method == "tools/list":
            return {"jsonrpc": "2.0", "id": request_id, "result": {"tools": TOOLS}}
        if method == "tools/call":
            try:
                result = self._tool_call(message.get("params") or {})
                return {"jsonrpc": "2.0", "id": request_id, "result": result}
            except AdapterError as error:
                return {"jsonrpc": "2.0", "id": request_id, "result": {
                    "content": [{"type": "text", "text": error.code}],
                    "isError": True,
                }}
            except Exception:
                # Never send provider exception strings, URLs, or credentials to
                # the model-facing MCP channel.
                return {"jsonrpc": "2.0", "id": request_id, "result": {
                    "content": [{"type": "text", "text": "internal_error"}],
                    "isError": True,
                }}
        return {"jsonrpc": "2.0", "id": request_id,
                "error": {"code": -32601, "message": "method_not_found"}}


def run_stdio(server: MCPStdioServer, stdin: TextIO = sys.stdin, stdout: TextIO = sys.stdout) -> None:
    """Serve newline-delimited JSON-RPC on stdio; diagnostics must go to stderr."""
    for line in stdin:
        line = line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
            response = server.handle(message)
        except (json.JSONDecodeError, TypeError, ValueError):
            response = {"jsonrpc": "2.0", "id": None,
                        "error": {"code": -32700, "message": "parse_error"}}
        if response is not None:
            stdout.write(json.dumps(response, ensure_ascii=False, separators=(",", ":")) + "\n")
            stdout.flush()
