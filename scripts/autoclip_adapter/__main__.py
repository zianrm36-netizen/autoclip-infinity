"""Launch the private AUTOCLIP read-only MCP stdio server.

The process is intended to be spawned by a trusted LibreChat host. Credentials
must be injected through a secret manager/environment and must never be supplied
as tool arguments or printed to stdout.
"""
from __future__ import annotations

import sys

from .mcp_stdio import MCPStdioServer, run_stdio
from .providers import RuntimeConfig, build_runtime
from .readonly import AdapterContext, ReadOnlyAutoClipAdapter


def main() -> int:
    try:
        config = RuntimeConfig.from_env()
        drive, jobs, user_id = build_runtime(config)
        adapter = ReadOnlyAutoClipAdapter(
            input_folder_id=config.input_folder_id,
            output_folder_id=config.output_folder_id,
            drive=drive,
            jobs=jobs,
        )
        server = MCPStdioServer(adapter, AdapterContext(user_id=user_id))
    except Exception:
        print("AUTOCLIP MCP startup failed: required private configuration is missing or invalid.", file=sys.stderr)
        return 2

    run_stdio(server)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
