from __future__ import annotations

import base64
import json
import mimetypes
import os
import re
import shutil
import subprocess
import threading
import urllib.error
import urllib.parse
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any


# Keep generated projects and media next to this app so everything stays local.
ROOT = Path(__file__).resolve().parent
OUTPUTS = ROOT / "outputs"
OUTPUTS.mkdir(exist_ok=True)
# Cap incoming requests so a large upload cannot consume unlimited local memory.
MAX_JSON_BYTES = 8 * 1024 * 1024
MAX_VIDEO_BYTES = 180 * 1024 * 1024
MAX_SOURCE_BYTES = 500 * 1024 * 1024
# These model IDs are centralized here in case the provider changes its catalog.
GEMINI_TEXT_MODEL = "gemini-3.8-flash"
GEMINI_IMAGE_MODEL = "gemini-3.1-flash-image"
POLYHAVEN_API = "https://api.polyhaven.com"
POLYHAVEN_LIBRARY = ROOT / "assets" / "polyhaven"
POLYHAVEN_LIBRARY.mkdir(parents=True, exist_ok=True)
_polyhaven_assets: dict[str, dict[str, Any]] | None = None


class APIError(Exception):
    """An expected request/provider error that should be returned to the browser."""

    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.status = status


def safe_filename(value: str) -> str:
    """Allow only generated output names, never arbitrary paths from the URL."""
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,80}\.(?:html|mp4|webm|mov|m4v|mkv|wav|mp3|m4a|ogg|png|jpg|jpeg|webp|glb)", value):
        raise APIError("Invalid output file name.", 404)
    return value


def apply_comfy_profile(workflow: dict[str, Any], profile: str) -> int:
    """Lower common API-workflow resolution, sampler steps, batch size, and VAE tile size."""
    if profile != "low":
        return 0
    changed = 0
    for node in workflow.values():
        if not isinstance(node, dict) or not isinstance(node.get("inputs"), dict):
            continue
        node_type = str(node.get("class_type", "")).lower()
        inputs = node["inputs"]
        if "steps" in inputs and isinstance(inputs["steps"], (int, float)) and inputs["steps"] > 10:
            inputs["steps"] = 10
            changed += 1
        if "batch_size" in inputs and isinstance(inputs["batch_size"], (int, float)) and inputs["batch_size"] > 1:
            inputs["batch_size"] = 1
            changed += 1
        if "width" in inputs and "height" in inputs and any(
            key in node_type for key in ("latent", "scale", "resize", "video", "image")
        ):
            try:
                width, height = int(inputs["width"]), int(inputs["height"])
                if width > 0 and height > 0 and max(width, height) > 768:
                    scale = min(1.0, 768 / max(width, height), 512 / min(width, height))
                    new_width = max(256, int(width * scale) // 64 * 64)
                    new_height = max(256, int(height * scale) // 64 * 64)
                    if (new_width, new_height) != (width, height):
                        inputs["width"], inputs["height"] = new_width, new_height
                        changed += 1
            except (TypeError, ValueError):
                pass
        if "tiled" in node_type:
            if "tile_size" in inputs and isinstance(inputs["tile_size"], (int, float)) and inputs["tile_size"] > 256:
                inputs["tile_size"] = 256
                changed += 1
            if "overlap" in inputs and isinstance(inputs["overlap"], (int, float)) and inputs["overlap"] > 32:
                inputs["overlap"] = 32
                changed += 1
    return changed


def request_json(url: str, *, method: str = "GET", headers: dict[str, str] | None = None,
                 data: bytes | None = None, timeout: int = 45) -> Any:
    """Send a JSON request to a provider and turn network failures into API errors."""
    request = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        body = error.read(4000).decode("utf-8", errors="replace")
        try:
            details = json.loads(body).get("error", {}).get("message", body)
        except (json.JSONDecodeError, AttributeError):
            details = body
        raise APIError(f"Provider returned HTTP {error.code}: {details}", 502) from error
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as error:
        raise APIError(f"Could not reach the provider: {error}", 502) from error


def polyhaven_json(url: str) -> Any:
    """Call the free Poly Haven public API with its required identifying User-Agent."""
    request = urllib.request.Request(url, headers={"User-Agent": "ShortsStudio/1.0 (local asset browser)"})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as error:
        raise APIError(f"Could not reach Poly Haven: {error}", 502) from error


def polyhaven_models() -> dict[str, dict[str, Any]]:
    """Fetch and cache only model metadata from Poly Haven."""
    global _polyhaven_assets
    if _polyhaven_assets is None:
        records = polyhaven_json(f"{POLYHAVEN_API}/assets?type=models")
        if not isinstance(records, dict):
            raise APIError("Poly Haven returned an unexpected asset list.", 502)
        _polyhaven_assets = records
    return _polyhaven_assets


def ranked_polyhaven_models(query: str, limit: int = 12) -> list[dict[str, Any]]:
    """Rank public model metadata with a small local token matcher."""
    terms = set(re.findall(r"[a-z0-9]{3,}", query.lower()))
    ignored = {"the", "and", "with", "from", "this", "that", "scene", "shot", "camera", "close", "slow", "wide", "show"}
    terms -= ignored
    results = []
    for asset_id, item in polyhaven_models().items():
        haystack = " ".join([asset_id.replace("_", " "), str(item.get("name", "")),
                             str(item.get("description", "")), str(item.get("category", "")),
                             " ".join(map(str, item.get("tags", [])))]).lower()
        score = sum(3 if term in asset_id or term in str(item.get("name", "")).lower() else 1
                    for term in terms if term in haystack)
        if score:
            results.append({"id": asset_id, "name": item.get("name", asset_id),
                            "description": item.get("description", ""), "tags": item.get("tags", []),
                            "thumbnail": item.get("thumbnail_url", ""), "score": score,
                            "url": f"https://polyhaven.com/a/{urllib.parse.quote(asset_id)}"})
    results.sort(key=lambda x: (-x["score"], x["name"].lower()))
    return results[:limit]


def local_polyhaven_models(query: str = "") -> list[dict[str, Any]]:
    """List downloaded Poly Haven models available to Blender."""
    results = []
    for folder in POLYHAVEN_LIBRARY.iterdir():
        if not folder.is_dir() or (query and query.lower() not in folder.name.lower()):
            continue
        files = [*folder.glob("*.glb"), *folder.glob("*.gltf"), *folder.glob("*.blend")]
        if files:
            results.append({"id": folder.name, "name": folder.name.replace("_", " "),
                            "path": str(files[0].resolve()), "local": True,
                            "url": f"https://polyhaven.com/a/{folder.name}"})
    return results


def require_local_comfy_url(value: str) -> str:
    """Restrict ComfyUI requests to loopback; this server must not proxy remote hosts."""
    parsed = urllib.parse.urlsplit(value.strip())
    if parsed.scheme not in ("http", "https") or parsed.hostname not in (
        "localhost", "127.0.0.1", "::1"
    ):
        raise APIError("ComfyUI must be running on this computer (localhost or 127.0.0.1).")
    if parsed.username or parsed.password:
        raise APIError("Credentials are not allowed in the ComfyUI URL.")
    return urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, parsed.path.rstrip("/"), "", ""))


def comfy_checkpoint_names(server: str) -> list[str]:
    """Return checkpoint names advertised by a trusted local ComfyUI instance."""
    info = request_json(f"{server}/object_info/CheckpointLoaderSimple", timeout=12)
    loader = info.get("CheckpointLoaderSimple", {}) if isinstance(info, dict) else {}
    required = loader.get("input", {}).get("required", {}) if isinstance(loader, dict) else {}
    choices = required.get("ckpt_name", []) if isinstance(required, dict) else []
    names = choices[0] if isinstance(choices, list) and choices else []
    return [str(name) for name in names if isinstance(name, str)] if isinstance(names, list) else []


def gemini_text(api_key: str, prompt: str) -> str:
    """Ask Gemini for structured text, returning its first generated text part."""
    if not api_key.strip():
        raise APIError("Add a Gemini API key in API & Tools settings.")
    url = (
        f"https://generativelanguage.googleapis.com/v1beta/models/"
        f"{GEMINI_TEXT_MODEL}:generateContent?key={urllib.parse.quote(api_key.strip())}"
    )
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.8, "responseMimeType": "application/json"},
    }
    response = request_json(
        url, method="POST",
        headers={"Content-Type": "application/json"},
        data=json.dumps(payload).encode("utf-8"),
    )
    try:
        return response["candidates"][0]["content"]["parts"][0]["text"]
    except (KeyError, IndexError, TypeError) as error:
        raise APIError("Gemini returned an empty or unexpected response.", 502) from error


def openai_text(api_key: str, prompt: str, model: str) -> str:
    """Ask the selected OpenAI model for a JSON storyboard."""
    if not api_key.strip():
        raise APIError("Add an OpenAI API key in API & Tools settings.")
    response = request_json(
        "https://api.openai.com/v1/chat/completions",
        method="POST",
        headers={
            "Authorization": "Bearer " + api_key.strip(),
            "Content-Type": "application/json",
        },
        data=json.dumps({
            "model": model,
            "messages": [{"role": "user", "content": prompt}],
            "response_format": {"type": "json_object"},
            "temperature": 0.8,
        }).encode("utf-8"),
        timeout=120,
    )
    try:
        return response["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as error:
        raise APIError("OpenAI returned an empty or unexpected response.", 502) from error


def make_hyperframes_html(title: str, scenes: list[dict[str, Any]], duration: int) -> str:
    """Build a standalone vertical HTML composition from the storyboard scenes."""
    escaped_title = json.dumps(title, ensure_ascii=True).replace("<", "\\u003c")
    scene_data = json.dumps(scenes, ensure_ascii=True).replace("<", "\\u003c")
    clips: list[str] = []
    starts_at = 0
    for index, scene in enumerate(scenes):
        # HyperFrames uses these timing attributes to place each scene on the timeline.
        length = max(1, int(scene.get("duration", duration / max(1, len(scenes)))))
        start = starts_at
        starts_at += length
        headline = scene.get("headline") or scene.get("title") or title
        narration = scene.get("narration") or scene.get("voiceover") or ""
        clips.append(
            f'<section class="scene scene-{index % 4}" data-start="{start}" '
            f'data-duration="{length}" data-track-index="1">'
            f'<div class="orb"></div><div class="spark">✦</div>'
            f'<p class="eyebrow">THE QUICK EXPLAINER · {index + 1:02d}</p>'
            f'<h1>{html_escape(str(headline))}</h1>'
            f'<div class="character"><span class="eye left"></span><span class="eye right"></span>'
            f'<span class="smile"></span></div>'
            f'<p class="caption">{html_escape(str(narration))}</p>'
            f'<div class="counter">{index + 1:02d} / {len(scenes):02d}</div></section>'
        )
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{html_escape(title)}</title>
<style>
*{{box-sizing:border-box}}html,body{{margin:0;width:100%;height:100%;background:#090c17;color:#fff;
font-family:Inter,Arial,sans-serif}}#root{{position:relative;width:1080px;height:1920px;overflow:hidden;
background:linear-gradient(150deg,#11152d,#20134a 56%,#101021)}}
.scene{{position:absolute;inset:0;display:flex;flex-direction:column;align-items:center;
justify-content:center;padding:140px 100px;text-align:center;overflow:hidden;opacity:0;
animation:show 1s linear both}}.scene:before{{content:"";position:absolute;width:1100px;height:1100px;
border-radius:50%;background:radial-gradient(circle,#814dff66,transparent 68%);top:-390px;right:-410px}}
.scene-1{{background:linear-gradient(140deg,#102b38,#0e4960)}}.scene-2{{background:linear-gradient(145deg,#32204b,#643274)}}
.scene-3{{background:linear-gradient(145deg,#103c36,#155d58)}}.eyebrow{{font-size:28px;letter-spacing:8px;
color:#c3b9ff;font-weight:800;z-index:1}}h1{{font-size:100px;line-height:1.04;max-width:880px;
letter-spacing:-5px;margin:50px 0;z-index:1}}.orb{{position:absolute;width:530px;height:530px;border-radius:50%;
background:radial-gradient(circle at 34% 28%,#fff5b4,#ffc64d 25%,#ec7c27 65%,#8a3d81);
box-shadow:inset -28px -45px 80px #43226888,0 45px 110px #0007;bottom:470px;animation:bob 3s ease-in-out infinite}}
.character{{position:absolute;bottom:520px;width:260px;height:260px;border-radius:50%;background:
radial-gradient(circle at 32% 24%,#fff7e2,#ffcc5e 27%,#f0883e 72%,#a43e6a);
box-shadow:inset -16px -25px 38px #562b6688,0 24px 70px #08071899;z-index:2;animation:bob 3s ease-in-out infinite}}
.eye{{position:absolute;width:24px;height:34px;background:#28213e;border-radius:50%;top:100px}}
.eye.left{{left:78px}}.eye.right{{right:78px}}.smile{{position:absolute;left:103px;top:147px;width:55px;height:25px;
border-bottom:7px solid #6b2a46;border-radius:50%}}.spark{{position:absolute;top:360px;right:145px;color:#ffe27c;
font-size:110px;animation:twinkle 2s infinite}}.caption{{position:absolute;bottom:190px;max-width:860px;
font-size:44px;line-height:1.25;color:#fff;z-index:2}}.counter{{position:absolute;bottom:85px;right:90px;
color:#d5c9ff;font-size:26px;letter-spacing:5px}}
@keyframes show{{0%,100%{{opacity:1}}}}@keyframes bob{{50%{{transform:translateY(-28px) rotate(3deg)}}}}
@keyframes twinkle{{50%{{transform:rotate(18deg) scale(1.15)}}}}
</style></head><body><main id="root" data-composition-id="main" data-start="0"
data-duration="{duration}" data-width="1080" data-height="1920">
{''.join(clips)}
</main><script>
window.__SHORTS_TITLE__={escaped_title};window.__SHORTS_SCENES__={scene_data};
// HyperFrames seeks data-timed clips; the browser preview uses the same scene sequence.
</script></body></html>"""


def html_escape(value: str) -> str:
    """Escape user/provider text before inserting it into generated HTML."""
    return (value.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;").replace("'", "&#x27;"))


def bounded_int(value: Any, default: int, minimum: int, maximum: int) -> int:
    """Use a safe default for malformed numeric input and clamp valid values."""
    try:
        return min(maximum, max(minimum, int(value)))
    except (ValueError, TypeError):
        return default


class StudioHandler(BaseHTTPRequestHandler):
    server_version = "ShortsStudio/1.0"

    def log_message(self, _format: str, *args: Any) -> None:
        # Default access logs can include sensitive query parameters, so disable them.
        return

    def send_json(self, data: Any, status: int = 200) -> None:
        """Return a JSON response without allowing browsers to cache API results."""
        payload = json.dumps(data).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(payload)

    def read_body(self, limit: int) -> bytes:
        """Read a bounded request body before parsing or storing it."""
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError as error:
            raise APIError("Invalid request length.") from error
        if length < 0 or length > limit:
            raise APIError(f"Request is too large (maximum {limit // (1024 * 1024)} MB).", 413)
        return self.rfile.read(length)

    def read_json(self) -> dict[str, Any]:
        """Parse a JSON object and reject invalid or oversized request payloads."""
        try:
            payload = json.loads(self.read_body(MAX_JSON_BYTES))
        except (json.JSONDecodeError, UnicodeDecodeError) as error:
            raise APIError("Request body must be valid JSON.") from error
        if not isinstance(payload, dict):
            raise APIError("Request body must be a JSON object.")
        return payload

    def do_GET(self) -> None:
        """Serve the UI, saved outputs, and read-only ComfyUI status/results."""
        parsed = urllib.parse.urlsplit(self.path)
        if parsed.path == "/":
            self.serve_file(ROOT / "index.html", "text/html; charset=utf-8")
            return
        if parsed.path in ("/settings", "/settings.html"):
            self.serve_file(ROOT / "settings.html", "text/html; charset=utf-8")
            return
        if parsed.path == "/styles.css":
            self.serve_file(ROOT / "styles.css", "text/css; charset=utf-8")
            return
        if parsed.path == "/api/status":
            # Report optional local tools so the UI can enable the matching exports.
            self.send_json({
                "hyperframes": bool(shutil.which("hyperframes")),
                "ffmpeg": bool(shutil.which("ffmpeg")),
                "node": bool(shutil.which("node")),
            })
            return
        if parsed.path == "/api/polyhaven/search":
            query = urllib.parse.parse_qs(parsed.query).get("q", [""])[0][:180]
            try:
                remote = ranked_polyhaven_models(query, 18)
                local = local_polyhaven_models(query)
                self.send_json({"results": remote, "local": local})
            except APIError as error:
                # The cached local library remains useful when the internet is unavailable.
                local = local_polyhaven_models(query)
                if local:
                    self.send_json({"results": [], "local": local, "warning": str(error)})
                else:
                    self.send_json({"error": str(error)}, error.status)
            return
        if parsed.path.startswith("/outputs/"):
            try:
                filename = safe_filename(parsed.path.removeprefix("/outputs/"))
                path = (OUTPUTS / filename).resolve()
                if path.parent != OUTPUTS.resolve() or not path.is_file():
                    raise APIError("Output file not found.", 404)
                self.serve_file(path, mimetypes.guess_type(path.name)[0] or "application/octet-stream")
            except APIError as error:
                self.send_json({"error": str(error)}, error.status)
            return
        if parsed.path == "/api/comfy/status":
            # The loopback check prevents arbitrary server-side HTTP requests.
            query = urllib.parse.parse_qs(parsed.query)
            try:
                server = require_local_comfy_url(query.get("server", ["http://127.0.0.1:8188"])[0])
                self.send_json(request_json(f"{server}/system_stats", timeout=5))
            except APIError as error:
                self.send_json({"error": str(error)}, error.status)
            return
        if parsed.path == "/api/comfy/checkpoints":
            query = urllib.parse.parse_qs(parsed.query)
            try:
                server = require_local_comfy_url(query.get("server", ["http://127.0.0.1:8188"])[0])
                names = comfy_checkpoint_names(server)
                self.send_json({"checkpoints": names})
            except APIError as error:
                self.send_json({"error": str(error)}, error.status)
            return
        if parsed.path == "/api/comfy/history":
            query = urllib.parse.parse_qs(parsed.query)
            try:
                server = require_local_comfy_url(query.get("server", ["http://127.0.0.1:8188"])[0])
                prompt_id = query.get("prompt_id", [""])[0]
                if not re.fullmatch(r"[a-fA-F0-9-]{8,64}", prompt_id):
                    raise APIError("Invalid ComfyUI prompt ID.")
                history = request_json(f"{server}/history/{prompt_id}", timeout=10)
                record = history.get(prompt_id, {})
                files = []
                # ComfyUI may return media from several output nodes and file types.
                for node_output in record.get("outputs", {}).values():
                    for kind in ("videos", "gifs", "images"):
                        for item in node_output.get(kind, []):
                            files.append({
                                "filename": item.get("filename", ""),
                                "subfolder": item.get("subfolder", ""),
                                "type": item.get("type", "output"),
                            })
                self.send_json({"done": bool(record), "files": files})
            except APIError as error:
                self.send_json({"error": str(error)}, error.status)
            return
        if parsed.path == "/api/comfy/file":
            query = urllib.parse.parse_qs(parsed.query)
            try:
                server = require_local_comfy_url(query.get("server", ["http://127.0.0.1:8188"])[0])
                filename = query.get("filename", [""])[0]
                subfolder = query.get("subfolder", [""])[0]
                file_type = query.get("type", ["output"])[0]
                if not re.fullmatch(r"[\w .()-]{1,180}", filename):
                    raise APIError("Invalid ComfyUI filename.")
                if subfolder and any(part in (".", "..") for part in subfolder.replace("\\", "/").split("/")):
                    raise APIError("Invalid ComfyUI subfolder.")
                if file_type not in ("output", "temp", "input"):
                    raise APIError("Invalid ComfyUI file type.")
                query_string = urllib.parse.urlencode({
                    "filename": filename, "subfolder": subfolder, "type": file_type,
                })
                # Proxy only validated filenames from the selected local ComfyUI instance.
                with urllib.request.urlopen(f"{server}/view?{query_string}", timeout=30) as response:
                    blob = response.read(MAX_VIDEO_BYTES + 1)
                    if len(blob) > MAX_VIDEO_BYTES:
                        raise APIError("ComfyUI output is too large to preview.", 413)
                    self.send_response(200)
                    self.send_header("Content-Type", response.headers.get("Content-Type", "video/mp4"))
                    self.send_header("Content-Length", str(len(blob)))
                    self.end_headers()
                    self.wfile.write(blob)
            except (APIError, urllib.error.URLError) as error:
                status = error.status if isinstance(error, APIError) else 502
                self.send_json({"error": str(error)}, status)
            return
        self.send_json({"error": "Not found."}, 404)

    def serve_file(self, path: Path, content_type: str) -> None:
        """Serve one already-validated file from the app's output directory."""
        try:
            body = path.read_bytes()
        except OSError:
            self.send_json({"error": "The requested file could not be read."}, 404)
            return
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self) -> None:
        """Route each browser action to its feature-specific handler."""
        try:
            if self.path == "/api/upload/source":
                self.upload_asset("source")
            elif self.path == "/api/upload/voice":
                self.upload_asset("voice")
            elif self.path == "/api/upload/model-image":
                self.upload_asset("model-image")
            elif self.path == "/api/model3d/generate":
                self.generate_model_3d()
            elif self.path == "/api/tts":
                self.generate_tts()
            elif self.path == "/api/ranking/render":
                self.render_ranking()
            elif self.path == "/api/blender/render":
                self.render_blender()
            elif self.path == "/api/polyhaven/download":
                self.download_polyhaven_model()
            elif self.path == "/api/polyhaven/agent":
                self.pick_polyhaven_models()
            elif self.path == "/api/script":
                self.create_script()
            elif self.path == "/api/stock":
                self.search_stock()
            elif self.path == "/api/image":
                self.create_image()
            elif self.path == "/api/comfy/queue":
                self.queue_comfy()
            elif self.path == "/api/comfy/image":
                self.queue_comfy_image()
            elif self.path == "/api/hyperframes":
                self.create_hyperframes()
            elif self.path == "/api/convert":
                self.convert_video()
            else:
                self.send_json({"error": "Not found."}, 404)
        except APIError as error:
            self.send_json({"error": str(error)}, error.status)
        except (OSError, ValueError, TypeError) as error:
            self.send_json({"error": f"Request could not be completed: {error}"}, 500)

    def upload_asset(self, kind: str) -> None:
        original = urllib.parse.unquote(self.headers.get("X-File-Name", ""))
        extension = Path(original).suffix.lower()
        allowed = {"source": {".mp4", ".webm", ".mov", ".m4v", ".mkv"},
                   "voice": {".wav", ".mp3", ".m4a", ".ogg", ".webm"},
                   "model-image": {".png", ".jpg", ".jpeg", ".webp"}}.get(kind)
        if not allowed or extension not in allowed:
            raise APIError("Choose a supported video, audio, or reference image file.")
        limit = MAX_SOURCE_BYTES if kind == "source" else 24 * 1024 * 1024 if kind == "model-image" else MAX_VIDEO_BYTES
        body = self.read_body(limit)
        if not body:
            raise APIError("The selected file is empty.")
        filename = f"{kind}-{uuid.uuid4().hex}{extension}"
        (OUTPUTS / filename).write_bytes(body)
        self.send_json({"filename": filename, "url": f"/outputs/{filename}"})

    def generate_model_3d(self) -> None:
        """Run the user's local TripoSR install on one uploaded scene reference image."""
        data = self.read_json()
        image_name = str(data.get("imageFile", ""))
        if not re.fullmatch(r"(?:model-image|image)-[a-f0-9]{32}\.(?:png|jpg|jpeg|webp)", image_name):
            raise APIError("Choose or generate a reference image for this scene first.")
        image_path = OUTPUTS / image_name
        if not image_path.is_file():
            raise APIError("The uploaded reference image was not found; choose it again.", 404)
        python_path = Path(str(data.get("pythonPath", "")).strip()).expanduser()
        repo_path = Path(str(data.get("repoPath", "")).strip()).expanduser()
        runner = repo_path / "run.py"
        if not python_path.is_file() or python_path.name.lower() not in ("python.exe", "python"):
            raise APIError("Set the Python executable from your TripoSR environment in API & Tools first.", 409)
        if not runner.is_file():
            raise APIError("Set the TripoSR folder containing run.py in API & Tools first.", 409)
        device = str(data.get("device", "cpu"))
        if device not in ("cpu", "cuda:0"):
            raise APIError("Choose CPU-safe or NVIDIA GPU mode.")
        token = uuid.uuid4().hex[:16]
        work = OUTPUTS / f"triposr-{token}"
        work.mkdir(parents=True, exist_ok=False)
        command = [str(python_path), str(runner), str(image_path), "--output-dir", str(work),
                   "--device", device, "--chunk-size", "1024" if device == "cpu" else "2048",
                   "--mc-resolution", "128", "--model-save-format", "glb"]
        try:
            result = subprocess.run(command, cwd=str(repo_path), capture_output=True, text=True,
                                    timeout=3600, check=False)
        except subprocess.TimeoutExpired as error:
            shutil.rmtree(work, ignore_errors=True)
            raise APIError("3D generation timed out after one hour. Try a smaller image or CPU-safe mode.", 504) from error
        mesh = work / "0" / "mesh.glb"
        if result.returncode or not mesh.is_file() or mesh.stat().st_size < 256:
            detail = (result.stderr or result.stdout or "TripoSR did not create a GLB.")[-2200:]
            shutil.rmtree(work, ignore_errors=True)
            raise APIError(f"Image-to-3D failed. Check TripoSR dependencies/model download. {detail}", 422)
        final_name = f"model-{token}.glb"
        final_path = OUTPUTS / final_name
        shutil.copy2(mesh, final_path)
        shutil.rmtree(work, ignore_errors=True)
        self.send_json({"filename": final_name, "url": f"/outputs/{final_name}",
                        "path": str(final_path.resolve()), "message": "3D model created locally. It is assigned to this scene; render the video to use it."})

    def download_polyhaven_model(self) -> None:
        data = self.read_json()
        asset_id = str(data.get("id", ""))
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", asset_id):
            raise APIError("Choose a valid Poly Haven model.")
        files = polyhaven_json(f"{POLYHAVEN_API}/files/{urllib.parse.quote(asset_id)}")
        candidates: list[tuple[int, str, str]] = []
        def collect(node: Any) -> None:
            if isinstance(node, dict):
                url = node.get("url")
                if isinstance(url, str):
                    parsed = urllib.parse.urlsplit(url)
                    suffix = Path(urllib.parse.unquote(parsed.path)).suffix.lower()
                    if suffix in (".glb", ".gltf", ".blend") and parsed.scheme == "https" and parsed.hostname == "dl.polyhaven.org":
                        priority = {".glb": 0, ".blend": 1, ".gltf": 2}[suffix]
                        candidates.append((priority, url, suffix))
                for value in node.values():
                    collect(value)
            elif isinstance(node, list):
                for value in node:
                    collect(value)
        collect(files)
        if not candidates:
            raise APIError("No Blender-compatible GLB, GLTF, or BLEND file was listed for this model.", 404)
        _, url, suffix = sorted(candidates, key=lambda item: item[0])[0]
        folder = POLYHAVEN_LIBRARY / asset_id
        folder.mkdir(parents=True, exist_ok=True)
        destination = folder / f"{asset_id}{suffix}"
        if not destination.is_file():
            request = urllib.request.Request(url, headers={"User-Agent": "ShortsStudio/1.0 (local asset browser)"})
            try:
                with urllib.request.urlopen(request, timeout=90) as response:
                    blob = response.read(300 * 1024 * 1024 + 1)
            except (urllib.error.URLError, TimeoutError) as error:
                raise APIError(f"Could not download the model: {error}", 502) from error
            if len(blob) > 300 * 1024 * 1024:
                raise APIError("This model file is larger than the 300 MB local import limit.", 413)
            if not blob:
                raise APIError("Poly Haven returned an empty model file.", 502)
            destination.write_bytes(blob)
        self.send_json({"id": asset_id, "name": asset_id.replace("_", " "),
                        "path": str(destination.resolve()), "local": True,
                        "url": f"https://polyhaven.com/a/{asset_id}"})

    def pick_polyhaven_models(self) -> None:
        """Match each storyboard scene to a public model; use local Ollama to rerank when available."""
        data = self.read_json()
        scenes = data.get("scenes")
        if not isinstance(scenes, list) or not scenes:
            raise APIError("Create a storyboard before asking the model agent to pick assets.")
        model_name = str(data.get("ollamaModel", "qwen3:4b")).strip()[:100] or "qwen3:4b"
        picks = []
        ai_used = False
        for index, scene in enumerate(scenes[:8]):
            if not isinstance(scene, dict):
                continue
            description = " ".join(str(scene.get(key, "")) for key in
                                    ("headline", "narration", "visual", "animation"))[:900]
            candidates = ranked_polyhaven_models(description, 10)
            chosen = candidates[0] if candidates else None
            reason = "Best metadata match from the scene description."
            if candidates:
                try:
                    prompt = ("Pick the single best 3D prop model for this storyboard scene. "
                              "Only select an id from the candidates. Do not invent a character or animation. "
                              "Return JSON: {\"id\":\"candidate_id\",\"reason\":\"short reason\"}.\nSCENE: "
                              + description + "\nCANDIDATES: " + json.dumps(candidates, ensure_ascii=False))
                    response = request_json("http://127.0.0.1:11434/api/chat", method="POST",
                        headers={"Content-Type": "application/json"},
                        data=json.dumps({"model": model_name, "messages": [{"role": "user", "content": "/no_think\n" + prompt}],
                                         "format": "json", "stream": False, "think": False,
                                         "options": {"temperature": 0.1, "num_ctx": 4096, "num_predict": 180}}).encode("utf-8"), timeout=45)
                    answer = json.loads(response.get("message", {}).get("content", "{}"))
                    found = next((item for item in candidates if item["id"] == answer.get("id")), None)
                    if found:
                        chosen = found
                        reason = str(answer.get("reason", reason))[:240]
                        ai_used = True
                except (APIError, json.JSONDecodeError, AttributeError, TypeError):
                    pass
            if chosen:
                picks.append({"sceneIndex": index, **chosen, "reason": reason})
        self.send_json({"picks": picks, "agent": f"Ollama · {model_name}" if ai_used else "Local metadata matcher",
                        "message": "Local Ollama reranked the suggested props." if ai_used else
                                   "Ollama was unavailable or returned no usable choice; showing local keyword matches."})

    @staticmethod
    def parse_timestamp(value: str) -> float:
        try:
            parts = [float(part) for part in value.strip().split(":")]
            if len(parts) == 1: result = parts[0]
            elif len(parts) == 2: result = parts[0] * 60 + parts[1]
            elif len(parts) == 3: result = parts[0] * 3600 + parts[1] * 60 + parts[2]
            else: raise ValueError
        except ValueError as error:
            raise APIError(f"Invalid timestamp: {value}") from error
        if result < 0: raise APIError("Timestamps cannot be negative.")
        return result

    def render_ranking(self) -> None:
        ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
        if not ffmpeg or not ffprobe:
            raise APIError("Install FFmpeg with ffprobe to render ranking videos.", 409)
        data = self.read_json()
        name = str(data.get("sourceFile", ""))
        if not re.fullmatch(r"source-[a-f0-9]{32}\.(?:mp4|webm|mov|m4v|mkv)", name):
            raise APIError("Upload a local source video first.")
        source = OUTPUTS / name
        if not source.is_file(): raise APIError("Source video not found.", 404)
        moments = data.get("moments")
        if not isinstance(moments, list) or not 2 <= len(moments) <= 5:
            raise APIError("Add 2-5 timestamp ranges.")
        ranges=[]; total=0.0
        for item in moments:
            start=self.parse_timestamp(str(item.get("start","")))
            end=self.parse_timestamp(str(item.get("end","")))
            if end <= start or end-start > 25: raise APIError("Each clip must be 0-25 seconds.")
            total += end-start; ranges.append((start,end))
        if total > 60: raise APIError("Selected moments exceed 60 seconds.")
        try:
            probe=subprocess.run([ffprobe,"-v","error","-show_entries","stream=codec_type","-of","json",str(source)],capture_output=True,text=True,timeout=30,check=True)
            has_audio=any(x.get("codec_type")=="audio" for x in json.loads(probe.stdout).get("streams",[]))
        except (subprocess.SubprocessError,json.JSONDecodeError) as error:
            raise APIError("Could not inspect source video.",422) from error
        graph=[]; audio="[0:a]" if has_audio else "[1:a]"
        font=r"C\:/Windows/Fonts/arial.ttf" if os.name=="nt" else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
        for i,(start,end) in enumerate(ranges):
            rank=len(ranges)-i
            graph.append(f"[0:v]trim=start={start:.3f}:end={end:.3f},setpts=PTS-STARTPTS,scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,setsar=1,drawtext=fontfile='{font}':text='RANK #{rank}':x=(w-text_w)/2:y=95:fontsize=60:fontcolor=white:box=1:boxcolor=black@0.62:boxborderw=20[v{i}]")
            graph.append(f"{audio}atrim=start={start:.3f}:end={end:.3f},asetpts=PTS-STARTPTS,aresample=48000[a{i}]")
        graph.append("".join(f"[v{i}][a{i}]" for i in range(len(ranges)))+f"concat=n={len(ranges)}:v=1:a=1[vcat][acat]")
        voice_name=str(data.get("voiceFile","")); voice=None
        if voice_name:
            if not re.fullmatch(r"voice-[a-f0-9]{32}\.(?:wav|mp3|m4a|ogg|webm)",voice_name): raise APIError("Invalid voice file.")
            voice=OUTPUTS/voice_name
            if not voice.is_file(): raise APIError("Voice file not found.",404)
            voice_input=1 if has_audio else 2
            graph.append(f"[acat]volume=0.32[original];[{voice_input}:a]aresample=48000[voice];[original][voice]amix=inputs=2:duration=first:dropout_transition=1[aout]")
        output=OUTPUTS/f"ranking-{uuid.uuid4().hex[:12]}.mp4"
        command=[ffmpeg,"-hide_banner","-loglevel","error","-y","-i",str(source)]
        if not has_audio: command += ["-f","lavfi","-i","anullsrc=channel_layout=stereo:sample_rate=48000"]
        if voice: command += ["-i",str(voice)]
        command += ["-filter_complex",";".join(graph),"-map","[vcat]","-map","[aout]" if voice else "[acat]","-c:v","libx264","-preset","veryfast","-crf","20","-pix_fmt","yuv420p","-r","30","-c:a","aac","-b:a","192k","-movflags","+faststart",str(output)]
        try: result=subprocess.run(command,capture_output=True,text=True,timeout=900,check=False)
        except subprocess.TimeoutExpired as error: raise APIError("Ranking render timed out.",504) from error
        if result.returncode or not output.is_file():
            output.unlink(missing_ok=True); raise APIError((result.stderr or "Ranking render failed.")[-1600:],422)
        self.send_json({"video":f"/outputs/{output.name}","message":"Ranking MP4 rendered locally."})

    def generate_tts(self) -> None:
        data=self.read_json(); spoken=str(data.get("text","")).strip()[:12000]; engine=str(data.get("engine",""))
        if not spoken: raise APIError("Add narration first.")
        name=f"voice-{uuid.uuid4().hex}.wav"; output=OUTPUTS/name
        if engine=="piper":
            exe=shutil.which("piper"); model=Path(str(data.get("model","")).strip()).expanduser()
            if not exe or not model.is_file() or model.suffix.lower()!=".onnx": raise APIError("Install Piper and choose a local .onnx model.",409)
            command=[exe,"--model",str(model),"--output_file",str(output)]; payload=spoken.encode()
        elif engine=="espeak":
            exe=shutil.which("espeak-ng") or shutil.which("espeak")
            if not exe: raise APIError("Install eSpeak NG and add it to PATH.",409)
            command=[exe,"--stdin","--stdout"]; payload=spoken.encode()
        elif engine=="windows" and os.name=="nt":
            exe=shutil.which("powershell") or shutil.which("pwsh")
            if not exe: raise APIError("Windows PowerShell is unavailable.",409)
            out=str(output).replace("'","''")
            ps=f"$t=[Console]::In.ReadToEnd(); Add-Type -AssemblyName System.Speech; $s=New-Object System.Speech.Synthesis.SpeechSynthesizer; $s.SetOutputToWaveFile('{out}'); $s.Speak($t); $s.Dispose()"
            command=[exe,"-NoProfile","-NonInteractive","-Command",ps]; payload=spoken.encode()
        else: raise APIError("Choose Piper, eSpeak NG, or Windows Speech.")
        try: result=subprocess.run(command,input=payload,capture_output=True,timeout=240,check=False)
        except subprocess.TimeoutExpired as error: raise APIError("Local TTS timed out.",504) from error
        if engine=="espeak" and result.returncode==0: output.write_bytes(result.stdout)
        if result.returncode or not output.is_file() or output.stat().st_size<44:
            output.unlink(missing_ok=True); raise APIError(result.stderr.decode("utf-8",errors="replace")[-800:] or "TTS did not create a WAV.",422)
        self.send_json({"filename":name,"url":f"/outputs/{name}"})

    def render_blender(self) -> None:
        data=self.read_json(); requested=str(data.get("blenderPath","")).strip()
        blender=str(Path(requested).expanduser()) if requested else shutil.which("blender")
        if not blender or not Path(blender).is_file(): raise APIError("Blender not found; install it or enter blender.exe path.",409)
        script=ROOT/"blender_render.py"
        if not script.is_file(): raise APIError("blender_render.py is missing.",500)
        raw=data.get("scenes")
        if not isinstance(raw,list) or not raw: raise APIError("Create a storyboard first.")
        scenes=[{"story_role":str(x.get("story_role",""))[:32],"headline":str(x.get("headline",""))[:100],"narration":str(x.get("narration",""))[:500],"caption":str(x.get("caption",""))[:160],"visual":str(x.get("visual",""))[:700],"camera":str(x.get("camera",""))[:240],"camera_move":str(x.get("camera_move",""))[:160],"animation":str(x.get("animation",""))[:500],"sound_design":str(x.get("sound_design",""))[:240],"duration":bounded_int(x.get("duration"),5,2,15)} for x in raw[:8] if isinstance(x,dict)]
        asset_path=str(data.get("assetPath"," ")).strip()
        if asset_path:
            model=Path(asset_path).expanduser()
            if model.suffix.lower() not in (".glb",".gltf",".blend") or not model.is_file(): raise APIError("The optional hero model must be an existing local .glb, .gltf, or .blend file.")
            asset_path=str(model.resolve())
        raw_paths=data.get("assetPaths", [])
        if not isinstance(raw_paths,list): raise APIError("Scene model assignments must be a list.")
        asset_paths=[]
        for value in raw_paths[:8]:
            value=str(value or "").strip()
            if value:
                model=Path(value).expanduser()
                if model.suffix.lower() not in (".glb",".gltf",".blend") or not model.is_file(): raise APIError("Each assigned scene model must be an existing local GLB, GLTF, or BLEND file.")
                value=str(model.resolve())
            asset_paths.append(value)
        ffmpeg=shutil.which("ffmpeg")
        if not ffmpeg: raise APIError("FFmpeg is required to encode Blender PNG frames as MP4.",409)
        token=uuid.uuid4().hex[:12]; output=OUTPUTS/f"explainer-{token}.mp4"; frames=OUTPUTS/f"explainer-{token}-frames"; cfg=OUTPUTS/f"blender-config-{token}.json"
        preset=str(data.get("renderPreset","balanced"))
        profile={"fast":{"resolution":540,"fps":24,"samples":8,"dof":False,"fragments":10},"balanced":{"resolution":720,"fps":24,"samples":16,"dof":True,"fragments":20},"final":{"resolution":1080,"fps":30,"samples":32,"dof":True,"fragments":32}}.get(preset)
        if not profile: raise APIError("Choose Fast draft, Balanced, or Final render quality.")
        cfg.write_text(json.dumps({"scenes":scenes,"topic":str(data.get("topic",""))[:500],"output":str(output),"frames":str(frames),"brand":str(data.get("brand",""))[:28],"assetPath":asset_path,"assetPaths":asset_paths,**profile},ensure_ascii=False),encoding="utf-8")
        render_timeout=3600 if preset=="final" else 1800
        try: result=subprocess.run([blender,"-b","-t","4","-P",str(script),"--",str(cfg)],capture_output=True,text=True,timeout=render_timeout,check=False)
        except subprocess.TimeoutExpired as error: raise APIError("Blender render timed out; switch to Fast draft or shorten the video to 20 seconds.",504) from error
        finally: cfg.unlink(missing_ok=True)
        if result.returncode or not frames.is_dir() or not any(frames.glob("frame_*.png")):
            output.unlink(missing_ok=True); raise APIError((result.stderr or result.stdout or "Blender render failed or produced no PNG frames.")[-1600:],422)
        pattern=str(frames/"frame_%04d.png")
        try:
            encode_preset="ultrafast" if preset=="fast" else "veryfast" if preset=="balanced" else "medium"
            encode_crf="22" if preset=="fast" else "20" if preset=="balanced" else "18"
            encoded=subprocess.run([ffmpeg,"-hide_banner","-loglevel","error","-y","-framerate",str(profile["fps"]),"-i",pattern,"-c:v","libx264","-preset",encode_preset,"-crf",encode_crf,"-pix_fmt","yuv420p","-movflags","+faststart",str(output)],capture_output=True,text=True,timeout=900,check=False)
        except subprocess.TimeoutExpired as error:
            raise APIError("FFmpeg MP4 encoding timed out; the rendered PNG frames were kept in outputs.",504) from error
        if encoded.returncode or not output.is_file():
            output.unlink(missing_ok=True); raise APIError((encoded.stderr or "MP4 encoding failed; rendered PNG frames were kept in outputs.")[-1600:],422)
        shutil.rmtree(frames,ignore_errors=True)
        voice_name=str(data.get("voiceFile",""))
        if voice_name:
            if not re.fullmatch(r"voice-[a-f0-9]{32}\.(?:wav|mp3|m4a|ogg|webm)",voice_name): raise APIError("Invalid voice file.")
            voice=OUTPUTS/voice_name; ffmpeg=shutil.which("ffmpeg")
            if not voice.is_file() or not ffmpeg: raise APIError("FFmpeg and a ready voice file are required.",409)
            mixed=OUTPUTS/f"explainer-{token}-mixed.mp4"
            mux=subprocess.run([ffmpeg,"-hide_banner","-loglevel","error","-y","-i",str(output),"-i",str(voice),"-map","0:v:0","-map","1:a:0","-c:v","copy","-af","apad","-shortest","-c:a","aac","-b:a","192k",str(mixed)],capture_output=True,text=True,timeout=300,check=False)
            if mux.returncode or not mixed.is_file(): mixed.unlink(missing_ok=True); raise APIError((mux.stderr or "Voice mix failed.")[-1200:],422)
            output.unlink(missing_ok=True); mixed.replace(output)
        render_height=profile["resolution"]*16//9
        self.send_json({"video":f"/outputs/{output.name}","message":f"Cinematic 3D explainer rendered locally at {profile['resolution']}×{render_height}, {profile['fps']} fps."})

    def create_script(self) -> None:
        data=self.read_json(); topic=str(data.get("topic","")).strip()[:500]
        if not topic: raise APIError("Add a topic or ranking theme first.")
        duration=bounded_int(data.get("duration"),30,15,60); mode=str(data.get("mode","explainer"))
        if mode not in ("explainer","ranking"): raise APIError("Choose explainer or funny-moment ranking.")
        moments=str(data.get("moments",""))[:3000]; style=str(data.get("style","3D cartoon explainer"))[:160]
        master_prompt=str(data.get("masterPrompt","" )).strip()[:2400]
        audience=str(data.get("audience","Curious minds"))[:100]
        friendly=bool(data.get("friendly",True))
        tone="Use friendly, jargon-free spoken English." if friendly else "Use precise, natural spoken English and briefly define necessary technical terms."
        brief=(f"Ranking theme: {topic}. User candidate notes: {moments or 'Use placeholders; do not invent source events.'}" if mode=="ranking" else f"Topic: {topic}. Visual style: {style}.")
        ending=("Add original commentary on why each chosen moment is funny; never invent events." if mode=="ranking" else "Be accurate, engaging, and end with a memorable takeaway.")
        if mode=="explainer":
            prompt=f"""You are the show's story editor, storyboard director, and 3D asset-prompt writer. Create a production-ready plan in English for a vertical YouTube Short.
Creator's exact brief: {brief}
Audience: {audience}. {tone}
Creator master prompt: {master_prompt or "No extra instructions; follow the production rules in this prompt."}
Keep it a single cause-and-effect explanation about one main subject. Do not add a second topic, unrelated metaphor, random object, or invented experiment. If the topic describes a hypothetical event, label it as a simulation and state only what the visual can honestly show. The final line must answer the opening question in plain language.
Create exactly 4 connected shots, in this order: HOOK asks the question; SETUP identifies the same subject and relevant parts; MECHANISM shows the cause and action; ANSWER states the outcome and takeaway. Every narration line must explain the current image and connect naturally to the previous line. Use natural spoken English, one short complete sentence per shot. Keep the same main subject, materials, and blue-grid studio in every shot. Aim for {duration} seconds total; the app will set exact scene timings.
Use the reference's visual language: vertical 9:16, soft horizon over a blue perspective grid, cinematic warm/cool studio lights, realistic material descriptions, macro close-ups, deliberate slow motion, clear anticipation and impact. Make each shot's camera, framing, subject position, lighting, and action concrete. Keep each animation action plausible for a single 3D prop that can be rotated, translated, or scaled; do not assume a rigged character or complex simulation.
For every shot, identify the one main physical hero object that should be reconstructed. Write a dedicated `object_prompt` for an image model: a single complete isolated object, front three-quarter view, centered, plain light neutral background, studio light, clear silhouette and realistic shape/material/color, no text/logo/watermark, no crop, no extra props. Keep the same hero object design consistent across shots when it is the same subject. Do not put motion, camera paths, scene layout, or captions inside this still-image prompt.
Return JSON only with exactly this shape:
{{"title":"clear topic-specific hook","scenes":[{{"role":"HOOK","headline":"short meaningful shot title","caption":"short phrase","narration":"one spoken sentence","visual":"exact subject, position, material and visible action","camera":"shot size, angle and focus target","camera_move":"one simple camera move","animation":"one plausible visible action in order","sound_design":"optional original sound cue","duration":5,"search_query":"main subject","object_name":"one physical hero object","object_prompt":"complete isolated hero object reference image prompt"}}]}}
Do not repeat a shot, contradict the outcome, claim measurements or facts not provided, or use vague filler such as 'here is the surprising truth'. {ending} No markdown."""
        else:
            prompt=f"""Write a coherent English YouTube Shorts funny-moment ranking about: {brief}
Create exactly 4 connected ranked moments with original commentary. Do not invent source events, timestamps, or reactions; use placeholders when notes are missing. Every narration line must explain the selected moment. End with a concise ranking takeaway. Follow this creator master prompt if it does not require invented source facts: {master_prompt}
Return JSON only with exactly this shape:
{{"title":"short ranking hook","scenes":[{{"role":"HOOK","headline":"short moment title","caption":"short phrase","narration":"one spoken sentence","visual":"describe only the supplied source moment","camera":"vertical crop and framing","camera_move":"simple reframing","animation":"subtitle or ranking marker beat","sound_design":"optional original cue","duration":5,"search_query":"moment topic"}}]}}
{ending} No markdown."""
        engine=str(data.get("scriptEngine","local"))
        gemini_key=str(data.get("geminiKey","")).strip()
        openai_key=str(data.get("openaiKey","")).strip()
        generated=None; source=""
        if engine=="gemini":
            if not gemini_key: raise APIError("Add a Gemini API key in API & Tools settings.")
            generated=gemini_text(gemini_key,prompt); source="Gemini"
        elif engine=="openai":
            model=str(data.get("openaiModel","gpt-4o-mini")).strip()[:100] or "gpt-4o-mini"
            generated=openai_text(openai_key,prompt,model); source=f"OpenAI · {model}"
        elif engine=="ollama":
            model=str(data.get("ollamaModel","qwen3:4b")).strip()[:100] or "qwen3:4b"
            response=request_json("http://127.0.0.1:11434/api/chat",method="POST",headers={"Content-Type":"application/json"},data=json.dumps({"model":model,"messages":[{"role":"user","content":"/no_think\n"+prompt}],"format":"json","stream":False,"think":False,"options":{"temperature":0.2,"num_ctx":8192,"num_predict":1400}}).encode("utf-8"),timeout=600)
            try: generated=response["message"]["content"]
            except (KeyError,TypeError) as error: raise APIError("Ollama returned an empty response.",502) from error
            source=f"Ollama · {model}"
        if generated is not None:
            try: result=json.loads(generated)
            except json.JSONDecodeError as error: raise APIError(f"{source} did not return valid storyboard JSON.",502) from error
            items=result.get("scenes")
            if not isinstance(items,list) or not items: raise APIError(f"{source} returned no scenes.",502)
            items=[x for x in items if isinstance(x,dict)]
            if len(items)<4: raise APIError(f"{source} returned only {len(items)} shots; it needs 4 connected shots. Try Create my storyboard again.",502)
            roles=["HOOK","SETUP","MECHANISM","ANSWER"] if mode=="explainer" else ["OPENING","MOMENT 1","MOMENT 2","RANKING TAKEAWAY"]
            scenes=[]
            for i,x in enumerate(items[:4]):
                visual=str(x.get("visual",""))[:700]
                object_name=str(x.get("object_name", "")).strip()[:100] or (str(x.get("search_query", topic)).strip()[:100] if mode=="explainer" else "")
                object_prompt=str(x.get("object_prompt", "")).strip()[:1800]
                if mode=="explainer" and not object_prompt:
                    object_prompt=f"One complete {object_name or topic} hero object, based on this scene: {visual}. High-quality cinematic 3D cartoon explainer asset, realistic coherent shape and materials, clear colors, centered front three-quarter view, whole object fully visible, isolated on a plain light neutral background with soft studio lighting. No text, labels, logos, watermark, extra props, collage, or cropping."
                scenes.append({"story_role":roles[i],"headline":str(x.get("headline",roles[i]))[:100],"caption":str(x.get("caption",""))[:160],"narration":str(x.get("narration",""))[:500],"visual":visual,"camera":str(x.get("camera","cinematic close-up, eye-level three-quarter angle"))[:240],"camera_move":str(x.get("camera_move","slow push-in"))[:160],"animation":str(x.get("animation","One clear action, then a short settle."))[:500],"sound_design":str(x.get("sound_design","Soft studio ambience."))[:240],"duration":0,"search_query":str(x.get("search_query",topic))[:100],"object_name":object_name,"object_prompt":object_prompt})
            per,extra=divmod(duration,len(scenes))
            for i,scene in enumerate(scenes): scene["duration"]=per+(1 if i<extra else 0)
            self.send_json({"title":str(result.get("title",topic))[:120],"scenes":scenes,"source":source}); return
        if mode=="ranking":
            notes=[line.strip() for line in moments.splitlines() if line.strip()][:4]
            templates=[(f"Funny moment #{i+1}",(notes[i] if i<len(notes) else f"Moment {i+1}: add timestamp and description")+". Add your own commentary.", "Use only selected, rights-checked footage") for i in range(4)]
        else:
            words=[x for x in re.split(r"[\s,!?]+",topic) if x]; subject=" ".join(words[:6]) or topic
            templates=[("The question",f"Let's answer one clear question about {subject}.","Establish the subject and the question"),("The setup",f"First, identify the important parts of {subject}.","Show the main parts"),("The mechanism",f"Now watch how those parts cause the result.","Show one cause and effect"),("The answer",f"That is the key idea behind {subject}.","End with the direct takeaway")]
        if mode=="explainer":
            templates=[(h,n,f"Cinematic 3D CGI visualization of {subject}; {v}") for h,n,v in templates]
        per=max(3,duration//len(templates))
        roles=["HOOK","SETUP","MECHANISM","ANSWER"]
        scenes=[{"story_role":roles[i],"headline":h,"narration":n,"caption":n,"visual":v,"camera":"Medium close-up, low three-quarter angle, hero object in sharp focus","camera_move":"Slow push-in with gentle lateral drift","animation":"Begin with a still anticipation, reveal the main motion, then settle before the next shot.","sound_design":"Soft studio room tone with one subtle original whoosh","duration":per,"search_query":topic,"object_name":subject if mode=="explainer" else "","object_prompt":f"One complete {subject} hero object. Cinematic 3D cartoon explainer, clear realistic silhouette, coherent materials and colors, centered front three-quarter view, fully visible on a plain light neutral background with soft studio lighting. No text, logos, watermark, extra objects, collage, or cropping." if mode=="explainer" else ""} for i,(h,n,v) in enumerate(templates)]
        scenes[-1]["duration"] += max(0,duration-sum(x["duration"] for x in scenes))
        self.send_json({"title":f"{topic[:80]}: explained","scenes":scenes,"source":"Local starter template"})

    def search_stock(self) -> None:
        """Search the chosen stock provider and return results with creator links."""
        data = self.read_json()
        query = str(data.get("query", "")).strip()[:160]
        source = data.get("source", "pexels")
        api_key = str(data.get("apiKey", "")).strip()
        if not query:
            raise APIError("Add a search phrase for stock footage.")
        if not api_key:
            raise APIError(f"Add your {source.title()} API key in API & Tools settings.")
        if source == "pexels":
            # Pexels uses its Authorization header and returns multiple video sizes.
            url = "https://api.pexels.com/v1/videos/search?" + urllib.parse.urlencode(
                {"query": query, "per_page": 12, "orientation": "portrait"}
            )
            response = request_json(url, headers={"Authorization": api_key})
            videos = []
            for video in response.get("videos", []):
                files = sorted(video.get("video_files", []),
                               key=lambda item: (item.get("height", 0), item.get("width", 0)))
                if not files:
                    continue
                videos.append({
                    "id": video.get("id"), "url": video.get("url"),
                    "image": video.get("image"), "duration": video.get("duration"),
                    "author": video.get("user", {}).get("name", "Pexels contributor"),
                    "author_url": video.get("user", {}).get("url"),
                    "download": files[-1].get("link"),
                })
            self.send_json({"source": "Pexels", "results": videos})
            return
        if source == "pixabay":
            # Pixabay authenticates with a query parameter and groups files by size.
            url = "https://pixabay.com/api/videos/?" + urllib.parse.urlencode({
                "key": api_key, "q": query, "per_page": 12, "safesearch": "true",
            })
            response = request_json(url)
            videos = []
            for video in response.get("hits", []):
                streams = video.get("videos", {})
                best = streams.get("large") or streams.get("medium") or streams.get("small") or {}
                if not best.get("url"):
                    continue
                videos.append({
                    "id": video.get("id"), "url": video.get("pageURL"),
                    "image": video.get("picture_id") and
                    f"https://i.vimeocdn.com/video/{video['picture_id']}_295x166.jpg",
                    "duration": video.get("duration"), "author": video.get("user", "Pixabay creator"),
                    "author_url": f"https://pixabay.com/users/{urllib.parse.quote(str(video.get('user', '')))}",
                    "download": best.get("url"),
                })
            self.send_json({"source": "Pixabay", "results": videos})
            return
        raise APIError("Choose Pexels or Pixabay.")

    def create_image(self) -> None:
        """Request one Gemini image and save it locally for the preview to reuse."""
        data = self.read_json()
        api_key = str(data.get("geminiKey", "")).strip()
        prompt = str(data.get("prompt", "")).strip()[:1500]
        if not api_key:
            raise APIError("Add your Gemini API key in API & Tools settings to generate an image.")
        if not prompt:
            raise APIError("Add an image description.")
        model = str(data.get("model", GEMINI_IMAGE_MODEL)).strip()
        if model not in ("gemini-3.1-flash-image", "gemini-3-pro-image"):
            raise APIError("Choose a supported Gemini image model.")
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{model}:generateContent?key={urllib.parse.quote(api_key)}"
        )
        response = request_json(
            url, method="POST", headers={"Content-Type": "application/json"},
            data=json.dumps({
                "contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {"responseModalities": ["TEXT", "IMAGE"]},
            }).encode("utf-8"), timeout=90,
        )
        image_data = None
        mime_type = "image/png"
        # Image responses contain inline image data among the candidate's content parts.
        for part in response.get("candidates", [{}])[0].get("content", {}).get("parts", []):
            inline = part.get("inlineData") or part.get("inline_data")
            if inline and inline.get("data"):
                image_data = inline["data"]
                mime_type = inline.get("mimeType") or inline.get("mime_type") or mime_type
                break
        if not image_data:
            raise APIError("Gemini did not return an image. Check model access and try again.", 502)
        try:
            image = base64.b64decode(image_data, validate=True)
        except (ValueError, base64.binascii.Error) as error:
            raise APIError("Gemini returned invalid image data.", 502) from error
        if len(image) > 20 * 1024 * 1024:
            raise APIError("Generated image is too large.", 502)
        extension = "webp" if "webp" in mime_type else "jpg" if "jpeg" in mime_type else "png"
        filename = f"image-{uuid.uuid4().hex}.{extension}"
        (OUTPUTS / filename).write_bytes(image)
        self.send_json({"url": f"/outputs/{filename}", "filename": filename})

    def queue_comfy_image(self) -> None:
        """Queue a low-memory, single-object image workflow in local ComfyUI."""
        data = self.read_json()
        server = require_local_comfy_url(str(data.get("server", "http://127.0.0.1:8188")))
        checkpoint = str(data.get("checkpoint", "")).strip()
        prompt = str(data.get("prompt", "")).strip()[:2400]
        profile = str(data.get("profile", "low"))
        if profile not in ("low", "workflow"):
            raise APIError("Choose Low VRAM or balanced image generation.")
        if not checkpoint or len(checkpoint) > 180 or any(part == ".." for part in checkpoint.replace("\\", "/").split("/")):
            raise APIError("Choose a valid ComfyUI checkpoint from API & Tools.")
        if not prompt:
            raise APIError("Add an object image prompt first.")
        try:
            available = comfy_checkpoint_names(server)
        except APIError as error:
            raise APIError(f"Could not read local ComfyUI checkpoints: {error}", 409) from error
        if checkpoint not in available:
            raise APIError("That checkpoint is not available in ComfyUI. Refresh the model list in API & Tools.", 409)
        workflow = {
            "1": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": checkpoint}},
            "2": {"class_type": "CLIPTextEncode", "inputs": {"text": prompt, "clip": ["1", 1]}},
            "3": {"class_type": "CLIPTextEncode", "inputs": {"text": "text, letters, watermark, logo, multiple objects, collage, cropped object, out of frame, blurry, low detail, extra parts", "clip": ["1", 1]}},
            "4": {"class_type": "EmptyLatentImage", "inputs": {"width": 512, "height": 512, "batch_size": 1}},
            "5": {"class_type": "KSampler", "inputs": {"seed": int.from_bytes(os.urandom(4), "big"), "steps": 16, "cfg": 6.5, "sampler_name": "euler", "scheduler": "normal", "denoise": 1, "model": ["1", 0], "positive": ["2", 0], "negative": ["3", 0], "latent_image": ["4", 0]}},
            "6": {"class_type": "VAEDecode", "inputs": {"samples": ["5", 0], "vae": ["1", 2]}},
            "7": {"class_type": "SaveImage", "inputs": {"filename_prefix": "ShortsStudio/object", "images": ["6", 0]}},
        }
        adjusted = apply_comfy_profile(workflow, profile)
        response = request_json(
            f"{server}/prompt", method="POST", headers={"Content-Type": "application/json"},
            data=json.dumps({"prompt": workflow}).encode("utf-8"), timeout=20,
        )
        if not response.get("prompt_id"):
            raise APIError("ComfyUI did not accept the image workflow.", 502)
        self.send_json({"prompt_id": response["prompt_id"], "adjusted": adjusted, "profile": profile})

    def queue_comfy(self) -> None:
        """Insert the user's prompt into a local ComfyUI API workflow and queue it."""
        data = self.read_json()
        server = require_local_comfy_url(str(data.get("server", "http://127.0.0.1:8188")))
        workflow = data.get("workflow")
        profile = str(data.get("profile", "low"))
        prompt = str(data.get("prompt", "")).strip()[:2000]
        if not isinstance(workflow, dict) or not workflow:
            raise APIError("Choose a ComfyUI API workflow JSON file first.")
        if not prompt:
            raise APIError("Add a video prompt.")
        encoded = json.dumps(workflow)
        if "{{PROMPT}}" not in encoded:
            raise APIError('Your workflow must include the text placeholder "{{PROMPT}}".')
        # Replacing the token in serialized JSON updates nested workflow prompt fields.
        encoded = encoded.replace("{{PROMPT}}", prompt)
        try:
            prompt_graph = json.loads(encoded)
        except json.JSONDecodeError as error:
            raise APIError("Could not prepare your ComfyUI workflow.") from error
        if profile not in ("low", "workflow"):
            raise APIError("Choose the Low VRAM profile or preserve workflow settings.")
        adjusted = apply_comfy_profile(prompt_graph, profile)
        response = request_json(
            f"{server}/prompt", method="POST",
            headers={"Content-Type": "application/json"},
            data=json.dumps({"prompt": prompt_graph}).encode("utf-8"), timeout=15,
        )
        if not response.get("prompt_id"):
            raise APIError("ComfyUI did not accept the workflow.", 502)
        self.send_json({"prompt_id": response["prompt_id"], "profile": profile, "adjusted": adjusted})

    def create_hyperframes(self) -> None:
        """Always export an editable composition; render MP4 only when CLI is installed."""
        data = self.read_json()
        title = str(data.get("title", "A quick explainer"))[:120]
        scenes = data.get("scenes")
        if not isinstance(scenes, list) or not scenes:
            raise APIError("Create a script before exporting a video project.")
        scenes = scenes[:8]
        duration = min(60, max(4, sum(
            bounded_int(scene.get("duration"), 5, 1, 60) for scene in scenes
        )))
        filename = f"short-{uuid.uuid4().hex[:12]}.html"
        composition = OUTPUTS / filename
        composition.write_text(make_hyperframes_html(title, scenes, duration), encoding="utf-8")
        cli = shutil.which("hyperframes")
        if not cli:
            # HyperFrames is optional; the browser's WebM recorder remains available.
            self.send_json({
                "project": f"/outputs/{filename}", "rendered": False,
                "message": "Editable HTML project created. HyperFrames is optional; use Blender render for the reference-style MP4 or Record MP4 for the browser animatic.",
            })
            return
        video_name = filename[:-5] + ".mp4"
        output_file = OUTPUTS / video_name
        try:
            # Run the local CLI with explicit input/output paths and a finite timeout.
            completed = subprocess.run(
                [cli, "render", "-c", str(composition), "-o", str(output_file)],
                cwd=OUTPUTS, capture_output=True, text=True, timeout=600, check=False,
            )
        except subprocess.TimeoutExpired as error:
            raise APIError("HyperFrames render timed out after 10 minutes.", 504) from error
        if completed.returncode != 0:
            detail = (completed.stderr or completed.stdout or "Unknown render error").strip()[-2000:]
            raise APIError(f"HyperFrames could not render this project: {detail}", 502)
        self.send_json({
            "project": f"/outputs/{filename}", "rendered": True,
            "video": f"/outputs/{video_name}", "message": "MP4 rendered with HyperFrames.",
        })

    def convert_video(self) -> None:
        """Convert a browser-recorded WebM to MP4 with optional local FFmpeg."""
        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            raise APIError("FFmpeg is not installed. Download the WebM instead (YouTube accepts WebM).", 409)
        content_type = self.headers.get("Content-Type", "").split(";")[0].strip().lower()
        if content_type not in ("video/webm", "video/mp4", "application/octet-stream"):
            raise APIError("Upload must be a WebM or MP4 video.")
        video = self.read_body(MAX_VIDEO_BYTES)
        if not video:
            raise APIError("The recorded video is empty.")
        input_name = f"recording-{uuid.uuid4().hex}.webm"
        output_name = f"short-{uuid.uuid4().hex[:12]}.mp4"
        input_path = OUTPUTS / input_name
        output_path = OUTPUTS / output_name
        input_path.write_bytes(video)
        try:
            # H.264 and yuv420p are widely supported by editing tools and video platforms.
            completed = subprocess.run(
                [ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", str(input_path),
                 "-map", "0:v:0", "-map", "0:a?", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                 "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
                 str(output_path)],
                capture_output=True, text=True, timeout=300, check=False,
            )
            if completed.returncode != 0 or not output_path.is_file():
                detail = (completed.stderr or "FFmpeg failed to encode the recording.").strip()[-1200:]
                raise APIError(detail, 502)
        except subprocess.TimeoutExpired as error:
            raise APIError("MP4 conversion timed out after five minutes.", 504) from error
        finally:
            # Delete the temporary recording even when conversion or encoding fails.
            input_path.unlink(missing_ok=True)
        self.send_json({"video": f"/outputs/{output_name}"})


class LocalHTTPServer(ThreadingHTTPServer):
    """Handle independent browser requests concurrently and reuse the local port."""

    daemon_threads = True
    allow_reuse_address = True


def main() -> None:
    """Start the local-only HTTP server; environment variables can change its port."""
    host = os.environ.get("SHORTS_HOST", "127.0.0.1")
            port = int(os.environ.get("SHORTS_PORT", "8765"))
    server = LocalHTTPServer((host, port), StudioHandler)
    print(f"Shorts Studio is running at http://{host}:{port}")
    print("Press Ctrl+C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping Shorts Studio.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
 
