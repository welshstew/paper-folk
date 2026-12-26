"""AI image-editing providers behind one small interface.

    provider = make("gemini", {"api_key": "...", "model": "..."})
    jpeg = provider.edit(photo_jpeg_bytes, "Add a friendly robot beside them")

Providers:
    gemini   Google Gemini "Nano Banana" (Interactions API)
    openai   OpenAI GPT Image (/v1/images/edits)
    flux     Black Forest Labs FLUX 3.1 / 3 / Kontext (submit + poll)
    grok     xAI Grok Imagine (/v1/images/edits, JSON body)
    openrouter  OpenRouter: one key for many models (Image API, /api/v1/images)
    local    Any OpenAI-compatible image server you run yourself, e.g.
             stable-diffusion.cpp's sd-server, LocalAI or Unsloth
    comfyui  Your own ComfyUI server, running a workflow (see comfyui.py)

Standard library only (Pillow for resizing). Every provider takes a base URL
so tests can point it at a fake server.
"""

from __future__ import annotations

import base64
import io
import json
import time
import urllib.error
import urllib.request
import uuid


class AIError(RuntimeError):
    """A provider call failed. `refused` is True when the service declined the request."""

    def __init__(self, msg, refused=False, status=None):
        super().__init__(msg)
        self.refused = refused
        self.status = status


# --------------------------------------------------------------------------- catalogue
# What the UI shows about each provider. Prices are rough per-image list prices
# (Nov 2026) for an edit at about 2K; check the provider before relying on them.
CATALOGUE = {
    "gemini": {
        "label": "Google Gemini (Nano Banana)",
        "where": "cloud",
        "default_model": "gemini-nano-banana-2.1",
        "models": ["gemini-nano-banana-2.1", "gemini-nano-banana-3", "gemini-3-pro-image",
                   "gemini-3.1-flash-image"],
        "default_url": "https://generativelanguage.googleapis.com",
        "key_env": "GEMINI_API_KEY",
        "key_help": "Google AI Studio > Get API key (billing must be enabled for image models).",
        "price": 0.05,
        "notes": "Strong at keeping people recognisable when editing. Refuses fewer requests than most, "
                 "but still blocks many named film characters. Adds an invisible SynthID watermark. "
                 "Nano Banana 3 is the newest and sharpest, and costs more.",
    },
    "openai": {
        "label": "OpenAI (GPT Image)",
        "where": "cloud",
        "default_model": "gpt-image-2.6-sunburst",
        "models": ["gpt-image-2.6-sunburst", "gpt-image-2.6-flare", "gpt-image-2.5-sunburst",
                   "gpt-image-2.5-flare", "gpt-image-2"],
        "default_url": "https://api.openai.com",
        "key_env": "OPENAI_API_KEY",
        "key_help": "platform.openai.com > API keys.",
        "price": 0.06,
        "notes": "Follows detailed instructions well. The strictest about named characters and real "
                 "people, and the slowest.",
    },
    "flux": {
        "label": "Black Forest Labs (FLUX)",
        "where": "cloud",
        "default_model": "flux-3.1-image",
        "models": ["flux-3.1-image", "flux-3-image", "flux-3-image-klein", "flux-kontext-pro",
                   "flux-kontext-max"],
        "default_url": "https://api.bfl.ai",
        "key_env": "BFL_API_KEY",
        "key_help": "dashboard.bfl.ai > API keys (pay-as-you-go credits).",
        "price": 0.04,
        "notes": "Built for editing an existing photo while keeping the rest of it. FLUX 3.1 is the "
                 "newest; FLUX 3 Klein is the cheapest; Kontext is the older model. Has a safety "
                 "tolerance setting; output is downloaded from a short-lived link.",
    },
    "grok": {
        "label": "xAI (Grok Imagine)",
        "where": "cloud",
        "default_model": "grok-imagine-image-2.0",
        "models": ["grok-imagine-image-2.0", "grok-imagine-image"],
        "default_url": "https://api.x.ai",
        "key_env": "XAI_API_KEY",
        "key_help": "console.x.ai > API Keys (prepaid credits or billing must be set up).",
        "price": 0.04,
        "notes": "Playful themes and characters, quick. Bills the photo you send as well as the "
                 "result, and charges for requests it blocks. Output links expire, so the app asks "
                 "for the image itself.",
    },
    "openrouter": {
        "label": "OpenRouter (many models, one key)",
        "where": "cloud",
        "default_model": "google/gemini-nano-banana-2.1",
        "models": ["google/gemini-nano-banana-2.1", "google/gemini-nano-banana-3",
                   "openai/gpt-image-2.6-sunburst", "black-forest-labs/flux-3-1-image",
                   "black-forest-labs/flux-3-image-klein", "bytedance-seed/seedream-5-5",
                   "qwen/qwen-image-3", "x-ai/grok-imagine-image-2.0"],
        "default_url": "https://openrouter.ai",
        "key_env": "OPENROUTER_API_KEY",
        "key_help": "openrouter.ai > Settings > API Keys (buy credits first).",
        "price": 0.04,
        "notes": "One key and one bill for models from Google, OpenAI, Black Forest Labs, ByteDance "
                 "(Seedream), Qwen and xAI, at about the providers' own prices. Each model keeps its "
                 "maker's content rules. A key can have its own credit limit.",
    },
    "local": {
        "label": "Local server (OpenAI-compatible)",
        "where": "local",
        "default_model": "",
        "models": [],
        "default_url": "http://localhost:7860",
        "key_env": None,
        "url_env": "LOCAL_AI_URL",
        "key_help": "Usually none. Point the base URL at your server, e.g. stable-diffusion.cpp "
                    "(sd-server) on tower with an AMD/NVIDIA card, LocalAI or Unsloth. "
                    "deploy/local-gpu sets one up on an NVIDIA laptop or PC.",
        "price": 0.0,
        "notes": "Free per image and photos never leave home. Speed and quality depend on your GPU and "
                 "model: an 8 GB card may take minutes per photo. No content rules except your own.",
    },
    "comfyui": {
        "label": "ComfyUI",
        "where": "local",
        "default_model": "",
        "models": [],
        "default_url": "http://localhost:8188",
        "key_env": None,
        "url_env": "COMFYUI_URL",
        "key_help": "The address of your ComfyUI server, e.g. http://tower:8188. Paper Folk runs a workflow "
                    "there for each photo; choose which one below.",
        "price": 0.0,
        "notes": "Free per image and photos never leave home. Runs a ComfyUI workflow, so it can also "
                 "do more than edits. Speed depends on your GPU and CPU: minutes a photo on a 12 GB "
                 "RX 6750 XT, so start a set and come back later.",
    },
}


def make(name, cfg, timeout=300):
    if name == "comfyui":
        from .comfyui import ComfyUI
        return ComfyUI(cfg or {}, timeout=timeout)
    cls = {"gemini": Gemini, "openai": OpenAIImages, "flux": FluxKontext, "grok": Grok,
           "openrouter": OpenRouter, "local": LocalOpenAI}.get(name)
    if not cls:
        raise AIError(f"Unknown AI provider: {name}")
    return cls(cfg or {}, timeout=timeout)


# --------------------------------------------------------------------------- helpers
def _http(method, url, headers=None, body=None, timeout=300):
    req = urllib.request.Request(url, data=body, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read(), r.headers.get("Content-Type", "")
    except urllib.error.HTTPError as e:
        detail = e.read().decode(errors="replace")[:500]
        if e.code in (401, 403):
            raise AIError("The AI service rejected the API key.", status=e.code) from None
        refused = e.code == 400 and any(w in detail.lower() for w in
                                        ("safety", "policy", "moderation", "blocked", "refus", "copyright",
                                        "prohibited"))
        if refused:
            raise AIError("The AI service declined this request (content policy).", refused=True,
                          status=e.code) from None
        raise AIError(f"HTTP {e.code} from the AI service: {detail[:200]}", status=e.code) from None
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise AIError(f"Could not reach the AI service: {getattr(e, 'reason', e)}") from None


def fit_jpeg(blob, max_px, quality=90):
    """Re-encode an image as JPEG no larger than max_px on its longest side."""
    from PIL import Image, ImageOps
    img = ImageOps.exif_transpose(Image.open(io.BytesIO(blob))).convert("RGB")
    img.thumbnail((max_px, max_px), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=quality)
    return buf.getvalue(), img.size


def nearest_aspect(w, h, options=("1:1", "4:3", "3:4", "3:2", "2:3", "5:4", "4:5", "16:9", "9:16")):
    r = w / h
    return min(options, key=lambda o: abs(int(o.split(":")[0]) / int(o.split(":")[1]) - r))


def multipart(fields, files):
    boundary = uuid.uuid4().hex
    out = []
    for k, v in fields.items():
        out.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
    for k, (name, blob, ctype) in files:
        out.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"; filename="{name}"\r\n'
                   f"Content-Type: {ctype}\r\n\r\n".encode() + blob + b"\r\n")
    out.append(f"--{boundary}--\r\n".encode())
    return b"".join(out), f"multipart/form-data; boundary={boundary}"


class Provider:
    name = ""

    def __init__(self, cfg, timeout=300):
        meta = CATALOGUE[self.name]
        self.key = (cfg.get("api_key") or "").strip()
        self.model = (cfg.get("model") or "").strip() or meta["default_model"]
        self.base = ((cfg.get("base_url") or "").strip() or meta["default_url"]).rstrip("/")
        self.timeout = timeout
        self.max_px = int(cfg.get("max_px") or 2048)

    def edit(self, image, prompt, refs=()):
        raise NotImplementedError

    def test(self):
        """Cheap check that the service is reachable and the key works. Returns a message."""
        raise NotImplementedError


# --------------------------------------------------------------------------- Gemini
class Gemini(Provider):
    name = "gemini"
    API_REVISION = "2026-05-20"

    def _headers(self):
        if not self.key:
            raise AIError("No Gemini API key set.")
        return {"x-goog-api-key": self.key, "Content-Type": "application/json",
                "Api-Revision": self.API_REVISION}

    def edit(self, image, prompt, refs=(), size="2K"):
        jpeg, (w, h) = fit_jpeg(image, self.max_px)
        content = [{"type": "text", "text": prompt},
                   {"type": "image", "mime_type": "image/jpeg", "data": base64.b64encode(jpeg).decode()}]
        for r in refs:
            content.append({"type": "image", "mime_type": "image/jpeg", "data": base64.b64encode(r).decode()})
        body = {"model": self.model, "input": content,
                "response_format": {"type": "image", "mime_type": "image/jpeg",
                                    "aspect_ratio": nearest_aspect(w, h), "image_size": size}}
        _, raw, _ = _http("POST", f"{self.base}/v1beta/interactions", self._headers(),
                          json.dumps(body).encode(), self.timeout)
        return self.extract_image(json.loads(raw))

    @staticmethod
    def extract_image(resp):
        """The last image the model produced (not its interim 'thought' images)."""
        images = []
        for step in resp.get("steps") or []:
            if step.get("type") != "model_output":
                continue
            for block in step.get("content") or []:
                if block.get("type") == "image" and block.get("data"):
                    images.append(block["data"])
        if not images and isinstance(resp.get("output_image"), dict):
            images.append(resp["output_image"].get("data"))
        if not images or not images[-1]:
            raise AIError("The AI service returned no image (it may have declined the request).",
                          refused=True)
        return base64.b64decode(images[-1])

    def test(self):
        _http("GET", f"{self.base}/v1beta/models/{self.model}", self._headers(), timeout=20)
        return f"Connected. Model {self.model} is available."


# --------------------------------------------------------------------------- OpenAI + local
class OpenAIImages(Provider):
    name = "openai"

    def _auth(self):
        if not self.key:
            raise AIError("No OpenAI API key set.")
        return {"Authorization": f"Bearer {self.key}"}

    def _size(self, w, h):
        return None  # let the model match the input image

    def edit(self, image, prompt, refs=()):
        jpeg, (w, h) = fit_jpeg(image, self.max_px)
        fields = {"prompt": prompt, "output_format": "jpeg", "n": "1"}
        if self.model:
            fields["model"] = self.model
        size = self._size(w, h)
        if size:
            fields["size"] = size
        files = [("image[]", ("photo.jpg", jpeg, "image/jpeg"))]
        files += [("image[]", (f"ref{i}.jpg", r, "image/jpeg")) for i, r in enumerate(refs)]
        body, ctype = multipart(fields, files)
        headers = dict(self._auth(), **{"Content-Type": ctype})
        _, raw, _ = _http("POST", f"{self.base}/v1/images/edits", headers, body, self.timeout)
        data = (json.loads(raw).get("data") or [{}])[0]
        if data.get("b64_json"):
            return base64.b64decode(data["b64_json"])
        if data.get("url"):
            return _http("GET", data["url"], timeout=self.timeout)[1]
        raise AIError("The AI service returned no image (it may have declined the request).", refused=True)

    def test(self):
        _http("GET", f"{self.base}/v1/models", self._auth(), timeout=20)
        return "Connected. The API key works."


class LocalOpenAI(OpenAIImages):
    name = "local"

    def __init__(self, cfg, timeout=900):
        super().__init__(cfg, timeout=max(timeout, 900))  # local GPUs can take minutes
        self.max_px = int(cfg.get("max_px") or 1024)      # small cards cope better with ~1 MP

    def _auth(self):
        return {"Authorization": f"Bearer {self.key}"} if self.key else {}

    def test(self):
        _, raw, _ = _http("GET", f"{self.base}/v1/models", self._auth(), timeout=20)
        try:
            names = [m.get("id") for m in json.loads(raw).get("data", [])]
        except (ValueError, AttributeError):
            names = []
        return "Connected." + (f" Models: {', '.join(n for n in names if n)}." if names else "")


# --------------------------------------------------------------------------- FLUX Kontext
class FluxKontext(Provider):
    name = "flux"

    def _headers(self):
        if not self.key:
            raise AIError("No Black Forest Labs API key set.")
        return {"x-key": self.key, "Content-Type": "application/json", "Accept": "application/json"}

    def _body(self, jpeg, w, h, prompt, refs):
        if self.model.startswith("flux-kontext"):
            return {"prompt": prompt, "input_image": base64.b64encode(jpeg).decode(),
                    "aspect_ratio": nearest_aspect(w, h, ("1:1", "4:3", "3:4", "3:2", "2:3", "16:9", "9:16")),
                    "output_format": "jpeg"}
        # FLUX 3 and 3.1: the photo is image 1, references follow; the result keeps its shape
        body = {"prompt": prompt, "output_format": "jpeg",
                "images": [base64.b64encode(b).decode() for b in (jpeg, *refs)][:10]}
        if self.model.startswith("flux-3.1"):
            body.update(aspect_ratio="match_first_image", resolution="match_first_image")
        elif "klein" not in self.model:  # Klein already matches the first image
            body["resolution"] = "match_input"
        return body

    def edit(self, image, prompt, refs=(), poll_every=1.5):
        jpeg, (w, h) = fit_jpeg(image, self.max_px)
        body = self._body(jpeg, w, h, prompt, refs)
        _, raw, _ = _http("POST", f"{self.base}/v1/{self.model}", self._headers(),
                          json.dumps(body).encode(), 60)
        sub = json.loads(raw)
        poll = sub.get("polling_url") or f"{self.base}/v1/get_result?id={sub.get('id')}"
        end = time.time() + self.timeout
        while time.time() < end:
            _, raw, _ = _http("GET", poll, self._headers(), timeout=30)
            res = json.loads(raw)
            status = res.get("status")
            if status == "Ready":
                return _http("GET", res["result"]["sample"], timeout=60)[1]
            if status in ("Content Moderated", "Request Moderated"):
                raise AIError("The AI service declined this request (content moderation).", refused=True)
            if status in ("Error", "Failed", "Task not found"):  # Pending/Reasoning/Generating: wait
                raise AIError(f"The AI service failed: {status}")
            time.sleep(poll_every)
        raise AIError("Timed out waiting for the AI service.")

    def test(self):
        _http("GET", f"{self.base}/v1/credits", self._headers(), timeout=20)
        return "Connected. The API key works."


# --------------------------------------------------------------------------- xAI Grok Imagine
class Grok(Provider):
    """xAI's image edit API. Same path as OpenAI's but a JSON body (multipart is refused), with
    the photo sent as a base64 data URL."""
    name = "grok"

    def _headers(self):
        if not self.key:
            raise AIError("No xAI API key set.")
        return {"Authorization": f"Bearer {self.key}", "Content-Type": "application/json"}

    @staticmethod
    def _image(jpeg):
        return {"url": "data:image/jpeg;base64," + base64.b64encode(jpeg).decode(), "type": "image_url"}

    def edit(self, image, prompt, refs=()):
        jpeg, (w, h) = fit_jpeg(image, self.max_px)
        body = {"model": self.model, "prompt": prompt, "n": 1, "response_format": "b64_json",
                "resolution": "2k" if max(w, h) > 1024 else "1k"}
        if refs:  # multi-image edit: the photo is <IMAGE_0>, references follow
            body["images"] = [self._image(jpeg)] + [self._image(r) for r in refs]
        else:
            body["image"] = self._image(jpeg)
        _, raw, _ = _http("POST", f"{self.base}/v1/images/edits", self._headers(),
                          json.dumps(body).encode(), self.timeout)
        data = (json.loads(raw).get("data") or [{}])[0]
        if data.get("respect_moderation") is False:
            raise AIError("The AI service declined this request (content moderation).", refused=True)
        if data.get("b64_json"):
            return base64.b64decode(data["b64_json"])
        if data.get("url"):
            return _http("GET", data["url"], timeout=self.timeout)[1]
        raise AIError("The AI service returned no image (it may have declined the request).", refused=True)

    def test(self):
        _http("GET", f"{self.base}/v1/image-generation-models/{self.model}", self._headers(), timeout=20)
        return f"Connected. Model {self.model} is available."


# --------------------------------------------------------------------------- OpenRouter
class OpenRouter(Provider):
    """OpenRouter's Image API: one key for image models from many makers. The photo goes as a
    base64 data URL in input_references; the result comes back inline (b64_json)."""
    name = "openrouter"

    def _headers(self):
        if not self.key:
            raise AIError("No OpenRouter API key set.")
        return {"Authorization": f"Bearer {self.key}", "Content-Type": "application/json"}

    @staticmethod
    def _ref(jpeg):
        return {"type": "image_url",
                "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(jpeg).decode()}}

    def _call(self, method, path, body=None, timeout=None):
        try:
            return _http(method, f"{self.base}{path}", self._headers(),
                         json.dumps(body).encode() if body is not None else None,
                         timeout or self.timeout)
        except AIError as e:
            if e.status == 402:
                raise AIError("OpenRouter: not enough credit on this account or key. Add credits at "
                              "openrouter.ai, or raise the key's credit limit.", status=402) from None
            raise

    def edit(self, image, prompt, refs=()):
        jpeg, _ = fit_jpeg(image, self.max_px)
        body = {"model": self.model, "prompt": prompt, "n": 1, "response_format": "b64_json",
                "input_references": [self._ref(jpeg)] + [self._ref(r) for r in refs]}
        _, raw, _ = self._call("POST", "/api/v1/images", body)
        data = (json.loads(raw).get("data") or [{}])[0]
        if data.get("b64_json"):
            return base64.b64decode(data["b64_json"])
        if data.get("url"):
            return _http("GET", data["url"], timeout=self.timeout)[1]
        raise AIError("The AI service returned no image (it may have declined the request).", refused=True)

    def test(self):
        _, raw, _ = self._call("GET", "/api/v1/key", timeout=20)
        info = (json.loads(raw) or {}).get("data") or {}
        left = info.get("limit_remaining")
        return "Connected. The API key works." + (
            f" ${left:.2f} left on this key's credit limit." if isinstance(left, (int, float)) else "")
