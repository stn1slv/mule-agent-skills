"""Stand-in for the Anthropic Messages API: the first agent turn writes FILE with a mistake, the next one ends. Logs requests."""

import json, sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

port, target, log = int(sys.argv[1]), sys.argv[2], sys.argv[3]
import re
SKILLS = sys.argv[4].split(",")


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_HEAD(self):
        self.send_response(200)
        self.end_headers()

    do_GET = do_HEAD

    def do_POST(self):
        req = json.loads(self.rfile.read(int(self.headers.get("content-length", 0))) or b"{}")
        with open(log, "a", encoding="utf-8") as f:
            f.write(json.dumps({"path": self.path, "body": req}) + "\n")
        if "count_tokens" in self.path:
            return self.reply({"input_tokens": 10})
        names = [t.get("name") for t in req.get("tools", [])]
        last = json.dumps(req.get("messages", [])[-1:])
        whole = json.dumps(req.get("messages", []))
        done = whole.count('"type": "tool_result"')
        block = {"type": "text", "text": "<summary>The user loaded the skills.</summary>" if "summary" in last else "done"}
        if "Skill" in names and "LOADSKILLS" in whole and "AFTERCOMPACT" not in whole and "summary" not in last and done < len(SKILLS):
            block = {"type": "tool_use", "id": f"toolu_{done + 1}", "name": "Skill", "input": {"skill": "mule-agent-skills:" + SKILLS[done]}}
        msg = {
            "id": "msg_1",
            "type": "message",
            "role": "assistant",
            "model": req.get("model", "x"),
            "content": [],
            "stop_reason": None,
            "stop_sequence": None,
            "usage": {"input_tokens": 1, "output_tokens": 1},
        }
        stop = "tool_use" if block["type"] == "tool_use" else "end_turn"
        if not req.get("stream"):
            return self.reply({**msg, "content": [block], "stop_reason": stop})
        start = {**block, "input": {}} if stop == "tool_use" else {**block, "text": ""}
        delta = (
            {"type": "input_json_delta", "partial_json": json.dumps(block["input"])}
            if stop == "tool_use"
            else {"type": "text_delta", "text": block.get("text", "")}
        )
        self.send_response(200)
        self.send_header("content-type", "text/event-stream")
        self.end_headers()
        for e in (
            {"type": "message_start", "message": msg},
            {"type": "content_block_start", "index": 0, "content_block": start},
            {"type": "content_block_delta", "index": 0, "delta": delta},
            {"type": "content_block_stop", "index": 0},
            {
                "type": "message_delta",
                "delta": {"stop_reason": stop, "stop_sequence": None},
                "usage": {"output_tokens": 1},
            },
            {"type": "message_stop"},
        ):
            self.wfile.write(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n".encode())

    def reply(self, body):
        data = json.dumps(body).encode()
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
