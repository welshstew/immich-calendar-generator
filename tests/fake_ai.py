"""A fake AI image service speaking the Gemini, OpenAI (and local OpenAI-compatible)
and FLUX Kontext APIs, for tests. Edits tint the photo red; a prompt containing
"REFUSE" is declined as a content-policy refusal."""

import base64
import io
import json
import re
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from PIL import Image

KEYS = {"gemini": "gem-key-123456", "openai": "oa-key-123456", "flux": "bfl-key-123456",
        "grok": "xai-key-123456"}


def tint(jpeg):
    img = Image.open(io.BytesIO(jpeg)).convert("RGB")
    r, g, b = img.split()
    img = Image.merge("RGB", (r.point(lambda v: min(255, v + 120)), g.point(lambda v: v // 2),
                              b.point(lambda v: v // 2)))
    buf = io.BytesIO()
    img.save(buf, "JPEG")
    return buf.getvalue()


def multipart_parts(body, ctype):
    boundary = re.search(r"boundary=(\S+)", ctype).group(1).encode()
    parts = {}
    for chunk in body.split(b"--" + boundary):
        if b"\r\n\r\n" not in chunk:
            continue
        head, data = chunk.split(b"\r\n\r\n", 1)
        name = re.search(rb'name="([^"]+)"', head).group(1).decode()
        parts.setdefault(name, []).append(data[:-2] if data.endswith(b"\r\n") else data)
    return parts


class FakeAI:
    def __init__(self):
        self.requests = []
        self.jobs = {}
        fake = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def send(self, code, payload, ctype="application/json"):
                body = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def body(self):
                return self.rfile.read(int(self.headers.get("Content-Length") or 0))

            def do_GET(self):
                fake.requests.append(("GET", self.path, dict(self.headers)))
                p = self.path
                if p.startswith("/v1beta/models/"):
                    if self.headers.get("x-goog-api-key") != KEYS["gemini"]:
                        return self.send(401, {"error": "bad key"})
                    return self.send(200, {"name": p})
                if p == "/v1/models":
                    auth = self.headers.get("Authorization", "")
                    if auth and auth != f"Bearer {KEYS['openai']}":
                        return self.send(401, {"error": "bad key"})
                    return self.send(200, {"data": [{"id": "fake-image-model"}]})
                if p.startswith("/v1/image-generation-models/"):
                    if self.headers.get("Authorization") != f"Bearer {KEYS['grok']}":
                        return self.send(401, {"error": "Incorrect API key provided"})
                    return self.send(200, {"id": p.rsplit("/", 1)[-1]})
                if p == "/v1/credits":
                    if self.headers.get("x-key") != KEYS["flux"]:
                        return self.send(403, {"detail": "bad key"})
                    return self.send(200, {"credits": 100})
                if p.startswith("/poll/"):
                    j = fake.jobs[p.split("/")[-1]]
                    j["polls"] += 1
                    if j["refuse"]:
                        return self.send(200, {"status": "Content Moderated"})
                    if j["polls"] < 2:
                        return self.send(200, {"status": "Pending"})
                    return self.send(200, {"status": "Ready", "result": {"sample": f"{fake.url}/sample/{j['id']}"}})
                if p.startswith("/sample/"):
                    return self.send(200, fake.jobs[p.split("/")[-1]]["image"], "image/jpeg")
                return self.send(404, {"error": "not found"})

            def do_POST(self):
                body = self.body()
                fake.requests.append(("POST", self.path, dict(self.headers)))
                if self.path == "/v1beta/interactions":
                    if self.headers.get("x-goog-api-key") != KEYS["gemini"]:
                        return self.send(401, {"error": {"message": "API key not valid"}})
                    req = json.loads(body)
                    text = next(c["text"] for c in req["input"] if c["type"] == "text")
                    img = next(c["data"] for c in req["input"] if c["type"] == "image")
                    if "REFUSE" in text:
                        return self.send(400, {"error": {"message": "Request blocked by safety policy"}})
                    out = base64.b64encode(tint(base64.b64decode(img))).decode()
                    return self.send(200, {"steps": [{"type": "thought", "summary": []},
                                                     {"type": "model_output",
                                                      "content": [{"type": "image", "data": out}]}]})
                if self.path == "/v1/images/edits" and self.headers.get("Content-Type") == "application/json":
                    # xAI Grok: JSON body, image as a data URL
                    if self.headers.get("Authorization") != f"Bearer {KEYS['grok']}":
                        return self.send(401, {"error": "Incorrect API key provided"})
                    req = json.loads(body)
                    if "REFUSE" in req["prompt"]:
                        return self.send(400, {"error": "Generated image rejected by content moderation."})
                    img = (req.get("image") or req["images"][0])["url"].split(",", 1)[1]
                    out = base64.b64encode(tint(base64.b64decode(img))).decode()
                    return self.send(200, {"data": [{"b64_json": out, "mime_type": "image/jpeg"}]})
                if self.path == "/v1/images/edits":
                    auth = self.headers.get("Authorization", "")
                    if auth and auth != f"Bearer {KEYS['openai']}":
                        return self.send(401, {"error": {"message": "Incorrect API key"}})
                    parts = multipart_parts(body, self.headers["Content-Type"])
                    prompt = parts["prompt"][0].decode()
                    if "REFUSE" in prompt:
                        return self.send(400, {"error": {"message": "Your request was rejected by the safety system"}})
                    out = base64.b64encode(tint(parts["image[]"][0])).decode()
                    return self.send(200, {"created": 1, "data": [{"b64_json": out}]})
                if self.path.startswith("/v1/flux-kontext"):
                    if self.headers.get("x-key") != KEYS["flux"]:
                        return self.send(403, {"detail": "Not authenticated"})
                    req = json.loads(body)
                    jid = uuid.uuid4().hex
                    fake.jobs[jid] = {"id": jid, "polls": 0, "refuse": "REFUSE" in req["prompt"],
                                      "image": tint(base64.b64decode(req["input_image"]))}
                    return self.send(200, {"id": jid, "polling_url": f"{fake.url}/poll/{jid}"})
                return self.send(404, {"error": "not found"})

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()
