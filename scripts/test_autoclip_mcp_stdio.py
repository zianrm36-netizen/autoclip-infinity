import io
import json
import unittest

from scripts.autoclip_adapter import AdapterContext, ReadOnlyAutoClipAdapter
from scripts.autoclip_adapter.mcp_stdio import MCPStdioServer, run_stdio


class FakeDrive:
    def list_direct_children(self, parent_id, *, page_size):
        return {"items": [{
            "id": "src-1", "name": "sample.mp4", "mime_type": "video/mp4",
            "size_bytes": 100, "parent_ids": [parent_id],
        }], "next_page": False}


class FakeJobs:
    def get_task_by_job_id(self, job_id):
        return {"status": "running", "stage": "harp"} if job_id == "job-1" else None

    def user_can_access_job(self, user_id, job_id):
        return user_id == "owner" and job_id == "job-1"

    def list_job_artifacts(self, job_id):
        return [{
            "id": "clip-1", "name": "clip.mp4", "mime_type": "video/mp4",
            "size_bytes": 10, "parent_job_id": job_id, "output_root_id": "output",
        }]

    def get_job_report(self, job_id):
        return {"job_id": job_id, "summary": "done", "api_token": "never-expose"}


def make_server():
    adapter = ReadOnlyAutoClipAdapter(
        input_folder_id="input", output_folder_id="output",
        drive=FakeDrive(), jobs=FakeJobs(),
    )
    return MCPStdioServer(adapter, AdapterContext(user_id="owner"))


class MCPStdioTests(unittest.TestCase):
    def test_initialize_and_tools_list(self):
        server = make_server()
        init = server.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}})
        self.assertEqual(init["result"]["protocolVersion"], "2024-11-05")
        self.assertIn("tools", init["result"]["capabilities"])
        listed = server.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        self.assertEqual(
            [tool["name"] for tool in listed["result"]["tools"]],
            ["list_drive_inputs", "get_job_status", "list_job_results", "get_job_report"],
        )

    def test_list_inputs_tool_returns_metadata(self):
        response = make_server().handle({
            "jsonrpc": "2.0", "id": 3, "method": "tools/call",
            "params": {"name": "list_drive_inputs", "arguments": {}},
        })
        result = response["result"]
        self.assertFalse(result["isError"])
        self.assertEqual(result["structuredContent"]["items"][0]["source_id"], "src-1")
        self.assertNotIn("download_url", result["structuredContent"]["items"][0])

    def test_job_tools_use_authenticated_context_and_return_redacted_data(self):
        server = make_server()
        status = server.handle({
            "jsonrpc": "2.0", "id": 4, "method": "tools/call",
            "params": {"name": "get_job_status", "arguments": {"job_id": "job-1"}},
        })
        self.assertEqual(status["result"]["structuredContent"]["status"], "running")
        report = server.handle({
            "jsonrpc": "2.0", "id": 5, "method": "tools/call",
            "params": {"name": "get_job_report", "arguments": {"job_id": "job-1"}},
        })
        self.assertNotIn("api_token", report["result"]["structuredContent"]["report"])

    def test_unknown_tool_and_invalid_arguments_are_safe(self):
        server = make_server()
        unknown = server.handle({
            "jsonrpc": "2.0", "id": 6, "method": "tools/call",
            "params": {"name": "run_shell", "arguments": {}},
        })
        self.assertTrue(unknown["result"]["isError"])
        self.assertEqual(unknown["result"]["content"][0]["text"], "unknown_tool")
        invalid = server.handle({
            "jsonrpc": "2.0", "id": 7, "method": "tools/call",
            "params": {"name": "list_drive_inputs", "arguments": {"folder_id": "other"}},
        })
        self.assertTrue(invalid["result"]["isError"])

    def test_invalid_initialize_params_are_rejected(self):
        response = make_server().handle({
            "jsonrpc": "2.0", "id": 9, "method": "initialize", "params": "not-an-object",
        })
        self.assertEqual(response["error"]["code"], -32602)

    def test_invalid_tool_params_do_not_leak_internal_errors(self):
        response = make_server().handle({
            "jsonrpc": "2.0", "id": 10, "method": "tools/call", "params": "not-an-object",
        })
        self.assertTrue(response["result"]["isError"])
        self.assertEqual(response["result"]["content"][0]["text"], "invalid_arguments")

    def test_notifications_have_no_response(self):
        self.assertIsNone(make_server().handle({
            "jsonrpc": "2.0", "method": "notifications/initialized",
        }))

    def test_stdio_round_trip_and_parse_error(self):
        incoming = "\n".join([
            json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping"}),
            "{broken",
            json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
        ]) + "\n"
        output = io.StringIO()
        run_stdio(make_server(), io.StringIO(incoming), output)
        messages = [json.loads(line) for line in output.getvalue().splitlines()]
        self.assertEqual(len(messages), 2)
        self.assertEqual(messages[0]["result"], {})
        self.assertEqual(messages[1]["error"]["code"], -32700)

    def test_provider_exceptions_are_not_leaked(self):
        server = make_server()
        server._adapter._drive.list_direct_children = lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("secret bearer token"))
        response = server.handle({
            "jsonrpc": "2.0", "id": 8, "method": "tools/call",
            "params": {"name": "list_drive_inputs", "arguments": {}},
        })
        self.assertEqual(response["result"]["content"][0]["text"], "internal_error")
        self.assertNotIn("secret bearer token", json.dumps(response))


if __name__ == "__main__":
    unittest.main()
