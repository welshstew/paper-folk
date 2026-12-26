"""ComfyUI workflows in Settings: the library, which one does each job, model overrides, import.

Saved in settings.json under ai.comfyui, next to the provider's enabled/base_url:

    "model":     the workflow id used for photo edits (AI sets, card looks)
    "tasks":     {task: workflow id} for the other jobs (upscale, cutout, fill, generate)
    "overrides": {workflow id: {node id: {input: value}}}, e.g. a model file the server
                 has under another name, or the text encoder moved to the CPU

Imported workflows live in /config/comfyui/<id>.json as {"meta": {...}, "workflow": {...}}.
"""

from __future__ import annotations

import datetime as dt
import os
import re
import time
import uuid

from ..ai.comfyui import (MODEL_EXTS, TASKS, Workflow, _options, check_boxes, check_graph, load_builtins,
                          parse_graph)
from ..ai.providers import AIError, make
from .config import read_json, write_json

WID_RE = re.compile(r"^[a-z0-9][a-z0-9.\-]{0,63}$")
LOADER_HINT = ("Loader", "LoaderModelOnly")
TUNABLE = ("device", "weight_dtype")  # besides model files, the loader settings worth offering
STATUS_TTL = 60  # seconds to keep a server check


class ComfyMixin:
    _comfy_cache = None

    # ------------------------------------------------------------------ storage
    def _comfy_dir(self):
        return os.path.join((self.shared or self).paths.config, "comfyui")   # the admin's, on a public server

    def _comfy_saved(self):
        return ((self.settings._saved().get("ai") or {}).get("comfyui")) or {}

    def _comfy_write(self, fn):
        with self.settings.lock:
            s = self.settings._own()
            c = s.setdefault("ai", {}).setdefault("comfyui", {})
            fn(c)
            write_json(self.paths.settings, s, mode=0o600)
        self._comfy_cache = None

    def comfy_library(self):
        lib = dict(load_builtins())
        d = self._comfy_dir()
        if os.path.isdir(d):
            for f in sorted(os.listdir(d)):
                if f.endswith(".json"):
                    data = read_json(os.path.join(d, f), None)
                    if data and "meta" in data and "workflow" in data:
                        lib[data["meta"]["id"]] = Workflow(data["meta"], data["workflow"])
        return lib

    def comfy_overrides(self):
        return self._comfy_saved().get("overrides") or {}

    def comfy_task_workflow(self, task):
        """The workflow id chosen for a task (edit: the provider's model), or the first that fits."""
        c = self._comfy_saved()
        lib = self.comfy_library()
        wid = c.get("model") if task == "edit" else (c.get("tasks") or {}).get(task)
        if wid in lib and lib[wid].task == task:
            return wid
        return next((w.id for w in lib.values() if w.task == task), None)

    def comfy_provider(self):
        """The ComfyUI provider with the library and overrides, or ValueError if not set up."""
        cfg = self.settings.ai_config("comfyui")
        if not cfg["enabled"]:
            raise ValueError("ComfyUI is not switched on in Settings.")
        if not cfg["base_url"]:
            raise ValueError("Set ComfyUI's address in Settings first.")
        cfg = dict(cfg, library=self.comfy_library(), overrides=self.comfy_overrides(),
                   model=self.comfy_task_workflow("edit") or "")
        return self._metered(make("comfyui", cfg))

    def comfy_ready(self, task):
        """True when ComfyUI is set up and has a workflow for the task (not checked against the server)."""
        try:
            self.comfy_provider()
        except ValueError:
            return False
        return self.comfy_task_workflow(task) is not None

    # ------------------------------------------------------------------ choices
    def set_comfy_task(self, task, wid):
        if task not in TASKS:
            raise ValueError("Unknown job for a workflow.")
        lib = self.comfy_library()
        if wid not in lib:
            raise KeyError("No such workflow")
        if lib[wid].task != task:
            raise ValueError(f"“{lib[wid].name}” is a {TASKS[lib[wid].task]['label'].lower()} workflow.")

        def put(c):
            if task == "edit":
                c["model"] = wid
            else:
                c.setdefault("tasks", {})[task] = wid
        self._comfy_write(put)
        return self.comfy_status(force=False)

    def set_comfy_override(self, wid, node, field, value):
        """Use another value (a model file, a device) in one box of a workflow; None goes back to the file's."""
        lib = self.comfy_library()
        if wid not in lib:
            raise KeyError("No such workflow")
        n = lib[wid].graph.get(str(node))
        if not n or field not in n["inputs"] or isinstance(n["inputs"][field], list):
            raise ValueError("That box has no such setting.")
        if value is not None and not isinstance(value, (str, int, float, bool)):
            raise ValueError("A setting is a single value.")

        def put(c):
            o = c.setdefault("overrides", {}).setdefault(wid, {}).setdefault(str(node), {})
            if value is None or value == n["inputs"][field]:
                o.pop(field, None)
            else:
                o[field] = value
            c["overrides"][wid] = {k: v for k, v in c["overrides"][wid].items() if v}
            if not c["overrides"][wid]:
                c["overrides"].pop(wid)
        self._comfy_write(put)
        return self.comfy_status(force=False)

    # ------------------------------------------------------------------ import
    def import_comfy_workflow(self, name, task, raw):
        name = (name or "").strip()
        if not 1 <= len(name) <= 60:
            raise ValueError("Give the workflow a name (up to 60 characters).")
        if task not in TASKS:
            raise ValueError("Choose what the workflow is for.")
        if len(raw or "") > 2_000_000:
            raise ValueError("That file is too big for a workflow.")
        graph = parse_graph(raw)
        problems = check_boxes(graph, task)
        if problems:
            raise ValueError("Paper Folk can't tell which boxes to fill in. " + " ".join(problems) +
                             " Rename the boxes in ComfyUI (right-click > Title), export again and retry.")
        check = None
        try:  # check it against the server now, if there is one
            check = check_graph(graph, self.comfy_provider().client.object_info())
        except (ValueError, AIError):
            pass
        wid = "my-" + uuid.uuid4().hex[:8]
        meta = {"id": wid, "name": name, "task": task, "about": "Imported from ComfyUI.",
                "created": dt.datetime.now().isoformat(timespec="seconds")}
        write_json(os.path.join(self._comfy_dir(), f"{wid}.json"), {"meta": meta, "workflow": graph})
        self._comfy_cache = None
        return {"workflow": Workflow(meta, graph).public(), "check": check}

    def delete_comfy_workflow(self, wid):
        if not WID_RE.match(wid or "") or not wid.startswith("my-"):
            raise ValueError("Only workflows you imported can be deleted.")
        path = os.path.join(self._comfy_dir(), f"{wid}.json")
        if not os.path.exists(path):
            raise KeyError("No such workflow")
        os.remove(path)

        def drop(c):
            (c.get("overrides") or {}).pop(wid, None)
            if c.get("model") == wid:
                c.pop("model")
            for t, w in list((c.get("tasks") or {}).items()):
                if w == wid:
                    c["tasks"].pop(t)
        self._comfy_write(drop)
        return {"deleted": wid}

    def comfy_workflow_json(self, wid):
        lib = self.comfy_library()
        if wid not in lib:
            raise KeyError("No such workflow")
        return lib[wid]

    # ------------------------------------------------------------------ status
    def comfy_status(self, force=False):
        """Everything the Settings page shows about ComfyUI workflows, checked against the server."""
        cache = self._comfy_cache
        if not force and cache and time.time() - cache[0] < STATUS_TTL:
            return cache[1]
        lib = self.comfy_library()
        overrides = self.comfy_overrides()
        info, server_error = None, None
        try:
            info = self.comfy_provider().client.object_info()
        except ValueError as e:
            server_error = str(e)
        except AIError as e:
            server_error = f"Couldn't read ComfyUI's boxes and models: {e}"
        flows = []
        for wf in lib.values():
            p = wf.public()
            p["overrides"] = overrides.get(wf.id) or {}
            if info is not None:
                c = check_graph(wf.graph, info, overrides.get(wf.id))
                p["check"] = c
                p["settings"] = self._comfy_loader_settings(wf, info, overrides.get(wf.id) or {})
            flows.append(p)
        tasks = {t: {"label": m["label"], "about": m["about"], "workflow": self.comfy_task_workflow(t)}
                 for t, m in TASKS.items()}
        out = {"server": None if info is None else "ok", "error": server_error, "tasks": tasks,
               "workflows": flows}
        self._comfy_cache = (time.time(), out)
        return out

    @staticmethod
    def _comfy_loader_settings(wf, info, over):
        """The choices worth offering per loader box: model files, device, weight type."""
        out = []
        for nid, n in wf.graph.items():
            if not n["class_type"].endswith(LOADER_HINT) or n["class_type"] not in info:
                continue
            spec = info[n["class_type"]].get("input") or {}
            specs = dict(spec.get("required") or {})
            specs.update(spec.get("optional") or {})
            for k, v in n["inputs"].items():
                if isinstance(v, list):
                    continue
                is_file = isinstance(v, str) and v.lower().endswith(MODEL_EXTS)
                if not is_file and k not in TUNABLE:
                    continue
                opts = _options(specs.get(k))
                if not opts:
                    continue
                cur = (over.get(nid) or {}).get(k, v)
                out.append({"node": nid, "title": (n.get("_meta") or {}).get("title") or n["class_type"],
                            "input": k, "default": v, "value": cur, "ok": cur in opts,
                            "choices": [o for o in opts if isinstance(o, str)][:400]})
        return out

