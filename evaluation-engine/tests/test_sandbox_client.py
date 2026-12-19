"""Contract tests for Python SandboxEngineClient matching Go sandboxd RPC routes."""

from __future__ import annotations

from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import threading

import pytest

from evaluation_engine import (
    ConversationSpecPayload,
    SandboxClientError,
    SandboxEngineClient,
)


def test_python_sandbox_client_roundtrip_and_auth_error():
    class _Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            return None

        def do_POST(self):
            if self.headers.get("Authorization") != "Bearer valid-tok":
                self.send_response(401)
                self.end_headers()
                self.wfile.write(b'{"error":"unauthorized"}')
                return
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length).decode("utf-8"))
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            if self.path.endswith("/StartRun"):
                self.wfile.write(json.dumps({"run_id": body["run_id"]}).encode("utf-8"))
            elif self.path.endswith("/GetRun"):
                self.wfile.write(
                    json.dumps(
                        {"run_id": body["run_id"], "state": "COMPLETED", "completed": 1, "total": 1}
                    ).encode("utf-8")
                )
            elif self.path.endswith("/StopRun"):
                self.wfile.write(
                    json.dumps(
                        {"run_id": body["run_id"], "state": "STOPPING", "completed": 0, "total": 1}
                    ).encode("utf-8")
                )
            elif self.path.endswith("/AckArtifact"):
                self.wfile.write(b'{"accepted":true}')

    httpd = HTTPServer(("127.0.0.1", 0), _Handler)
    port = httpd.server_address[1]
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()

    try:
        client = SandboxEngineClient(f"http://127.0.0.1:{port}", service_token="valid-tok")
        rid = client.start_run(
            run_id="run-py-1",
            config_digest="sha256-py",
            agent_version_id="img@sha256:1",
            parallelism=2,
            conversations=[
                ConversationSpecPayload(
                    conversation_id="c1", input_ref="in-1", scenario_ref="sc-1"
                )
            ],
        )
        assert rid == "run-py-1"
        st = client.get_run("run-py-1")
        assert st.state == "COMPLETED" and st.completed == 1
        assert client.ack_artifact(run_id="run-py-1", session_id="s-1", digest="sha256-d") is True

        bad_client = SandboxEngineClient(f"http://127.0.0.1:{port}", service_token="wrong")
        with pytest.raises(SandboxClientError) as exc_info:
            bad_client.get_run("run-py-1")
        assert exc_info.value.status_code == 401
    finally:
        httpd.shutdown()
        httpd.server_close()
