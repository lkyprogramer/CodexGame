"""Loopback-only streaming relay for Pi's effective settings and Astral request IDs."""
import hashlib
import http.client
import json
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class Relay(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def do_POST(self):
        if self.path != "/v1/chat/completions" or self.headers.get("Authorization") != "Bearer t60-local":
            self.send_error(403)
            return
        started = time.monotonic()
        with self.server.lock:
            sequence = len(self.server.records) + 1
            record = {"sequence": sequence}
            self.server.records.append(record)
        engine = None
        upstream_socket = None
        try:
            size = int(self.headers.get("Content-Length", 0))
            if not 0 < size <= 4 * 1024 * 1024:
                raise ValueError("invalid request body size")
            payload = self.rfile.read(size)
            body = json.loads(payload)
            messages = body["messages"]
            system = [m.get("content") for m in messages if m.get("role") == "system"]
            profile = self.server.profile
            names = ("model", "temperature", "reasoning_effort", "max_tokens", "stream")
            record.update({key: body.get(key) for key in names})
            record["request_sha256"] = hashlib.sha256(payload).hexdigest()
            if (
                record["model"] != self.server.model or record["temperature"] != profile["temperature"]
                or record["reasoning_effort"] != profile["reasoning_effort"]
                or record["max_tokens"] != profile["max_tokens"] or record["stream"] is not True
                or not any(f"Date: {profile['system_prompt_date']}" in str(text) for text in system)
            ):
                raise ValueError("Pi request differs from the frozen profile")
            (self.server.output / f"http-{sequence:03d}.request.json").write_bytes(payload)
            engine = http.client.HTTPConnection("127.0.0.1", self.server.upstream, timeout=self.server.timeout)
            # HTTPConnection can relinquish .sock to HTTPResponse at getresponse().
            # Retain the actual socket so a stalled SSE read can always be interrupted.
            upstream_socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            upstream_socket.settimeout(self.server.timeout)
            self.server.track_upstream(upstream_socket)
            upstream_socket.connect(("127.0.0.1", self.server.upstream))
            engine.sock = upstream_socket
            engine.request("POST", self.path, payload, {"Content-Type": "application/json", "Connection": "close"})
            with engine.getresponse() as response, (self.server.output / f"http-{sequence:03d}.response").open("wb") as output:
                record["http_status"] = response.status
                self.send_response(response.status)
                self.send_header("Content-Type", response.getheader("Content-Type", "text/plain"))
                self.send_header("Connection", "close")
                self.end_headers()
                terminal = False
                for line in iter(response.readline, b""):
                    output.write(line)
                    if line.startswith(b"data:"):
                        data = line[5:].strip()
                        if data == b"[DONE]":
                            terminal = True
                        else:
                            event = json.loads(data)
                            if not event.get("error") or event.get("id") is not None:
                                self.server.check_request_id(record, event.get("id"))
                            if event.get("error"):
                                record["error"] = event["error"]
                            if event.get("usage"):
                                record["usage"] = event["usage"]
                            for choice in event.get("choices", []):
                                if choice.get("finish_reason"):
                                    record["finish_reason"] = choice["finish_reason"]
                                delta = choice.get("delta") or {}
                                visible = any(delta.get(field) for field in ("content", "reasoning_content", "tool_calls"))
                                if visible and "first_delta_seconds" not in record:
                                    record["first_delta_seconds"] = time.monotonic() - started
                    self.wfile.write(line)
                    self.wfile.flush()
                    if terminal and not line.strip():
                        record["done"] = True
                        break
                if response.status == 200 and not record.get("done"):
                    raise ValueError("SSE stream ended before [DONE]")
        except ValueError as error:
            record["error"] = str(error)
            if "http_status" not in record and not self.server.stopping:
                self.send_error(400)
        except (OSError, http.client.HTTPException) as error:
            record["error"] = str(error)
            if "http_status" not in record and not self.server.stopping:
                self.send_error(502)
        finally:
            if engine is not None:
                engine.close()
            if upstream_socket is not None:
                self.server.release_upstream(upstream_socket)
            if self.server.stopping and not record.get("done"):
                record["relay_cancelled"] = True
            record["elapsed_seconds"] = time.monotonic() - started
            with self.server.lock, (self.server.output / "http.jsonl").open("a") as trace:
                trace.write(json.dumps(record, ensure_ascii=False) + "\n")


class Server(ThreadingHTTPServer):
    def __init__(self, upstream, model, profile, output, timeout):
        super().__init__(("127.0.0.1", 0), Relay)
        self.upstream = upstream
        self.model = model
        self.profile = profile
        self.output = output
        self.timeout = timeout
        self.lock = threading.Lock()
        self.records = []
        self.condition = threading.Condition(self.lock)
        self.downstreams = set()
        self.upstreams = set()
        self.seen_ids = set()
        self.stopping = False

    def check_request_id(self, record, request_id):
        if not isinstance(request_id, str) or not request_id.strip():
            raise ValueError("SSE chunk missing request id")
        with self.lock:
            if "request_id" in record:
                if request_id != record["request_id"]:
                    raise ValueError("SSE request id changed within a response")
            elif request_id in self.seen_ids:
                raise ValueError("SSE request id reused across requests")
            else:
                self.seen_ids.add(request_id)
                record["request_id"] = request_id

    def process_request(self, request, client_address):
        with self.lock:
            self.downstreams.add(request)
        try:
            super().process_request(request, client_address)
        except BaseException:
            self.release_downstream(request)
            raise

    def release_downstream(self, request):
        with self.condition:
            self.downstreams.discard(request)
            self.condition.notify_all()

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.release_downstream(request)

    def track_upstream(self, sock):
        with self.lock:
            if self.stopping:
                raise OSError("relay stopped before upstream request")
            self.upstreams.add(sock)

    def release_upstream(self, sock):
        with self.lock:
            self.upstreams.discard(sock)
        sock.close()

    def stop_and_join(self, timeout=5):
        """Stop acceptance, interrupt open sockets, and await the final per-request receipts.

        Call from outside serve_forever (poll_interval <= 0.05). TimeoutError means
        the trial is incomplete and another trial must not start.
        """
        self.shutdown()
        with self.lock:
            self.stopping = True
            sockets = list(self.downstreams | self.upstreams)
        self.server_close()
        for sock in sockets:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            sock.close()
        with self.condition:
            if not self.condition.wait_for(lambda: not self.downstreams, timeout):
                raise TimeoutError("T60 relay handlers did not stop; trial evidence is incomplete")
