/* Paper Folk: small plain-JS layer over the JSON API. */
(function () {
  "use strict";
  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));
  const YEAR = document.body.dataset.year;
  /* Icons from the sprite in base.html (one monochrome set, drawn in currentColor). */
  const icon = (name, label) => `<svg class="ic" ${label ? `role="img" aria-label="${label}"` : 'aria-hidden="true"'}><use href="#i-${name}"/></svg>`;

  async function api(method, url, body) {
    const opts = { method, headers: { Accept: "application/json" } };
    // In a shared space: what this page has seen, so an edit to something someone else has
    // just changed is refused rather than quietly overwriting it (activity.py).
    if (method !== "GET" && document.body.dataset.seq) opts.headers["X-PF-Seen"] = document.body.dataset.seq;
    if (body !== undefined) {
      opts.headers["Content-Type"] = "application/json";
      opts.body = JSON.stringify(body);
    }
    let res;
    try {
      res = await fetch(url, opts);
    } catch (e) {
      throw new Error("Can't reach the calendar app. Is the container running?");
    }
    const data = await res.json().catch(() => ({}));
    if (res.status === 401 && data.code === "signed_out") {   // public server: the session ended
      location.href = `/login?next=${encodeURIComponent(location.pathname + location.search)}`;
      throw new Error("Sign in again to carry on.");
    }
    // 409 with a job body means "already running": follow that job instead.
    if (!res.ok && !(res.status === 409 && data.id)) throw new Error(data.error || `HTTP ${res.status}`);
    return { status: res.status, data };
  }

  function toast(msg, kind = "ok") {
    const t = document.createElement("div");
    t.className = `toast ${kind}`;
    t.textContent = msg;
    $("#toasts").append(t);
    setTimeout(() => t.remove(), kind === "error" ? 9000 : 3500);
  }

  async function busy(btn, fn) {
    const old = btn.innerHTML;  // keeps any icon
    btn.disabled = true;
    btn.classList.add("busy");
    try {
      return await fn();
    } catch (e) {
      toast(e.message, "error");
    } finally {
      btn.disabled = false;
      btn.classList.remove("busy");
      btn.innerHTML = old;
    }
  }

  /* Poll a background job, updating a .progress element, until it finishes. */
  async function follow(job, box) {
    box.hidden = false;
    const bar = $(".bar span", box), msg = $(".msg", box);
    for (;;) {
      msg.textContent = job.message;
      if (bar) bar.style.width = job.total ? `${Math.round((100 * job.done) / job.total)}%` : "";
      box.classList.toggle("error", job.status === "error");
      if (job.status === "done") return job;
      if (job.status === "error") {
        msg.textContent = job.error;
        throw new Error(job.error);
      }
      await new Promise((r) => setTimeout(r, 600));
      job = (await api("GET", `/api/jobs/${job.id}`)).data;
    }
  }

  /* Scale A4 page iframes (794 x 1123 CSS px) to fit their .frame box. */
  function fitFrames() {
    const ro = new ResizeObserver((entries) => {
      for (const en of entries)
        en.target.style.setProperty("--s", en.contentRect.width / (parseFloat(en.target.dataset.w) || 794));
    });
    $$(".frame").forEach((f) => ro.observe(f));
  }
  document.addEventListener("DOMContentLoaded", fitFrames);
  if (document.readyState !== "loading") fitFrames();

  /* Move & zoom editor in a <dialog> (#adjust markup). cropCss() mirrors
     immichcal.render.crop_style(). open({id, label, ratio, crop}); onSave gets
     {id, x, y, zoom} rounded for the API. */
  function cropCss(x, y, z) {
    let css = `object-fit:cover;width:100%;height:100%;object-position:${x}% ${y}%`;
    if (z > 1.0001) {
      const k = 1 - 1 / z;
      css += `;transform-origin:${x}% ${y}%;transform:scale(${z})` +
             `;clip-path:inset(${y * k}% ${(100 - x) * k}% ${(100 - y) * k}% ${x * k}%)`;
    }
    return css;
  }
  function moveZoom(adj, onSave) {
    const box = $(".adj-box", adj), pic = $("img", box);
    const zoomIn = $("input[type=range]", adj), zoomOut = $("output", adj);
    let A = null, start = null;
    function draw() {
      pic.style.cssText = cropCss(A.x, A.y, A.zoom);
      zoomIn.value = A.zoom;
      zoomOut.textContent = `${A.zoom.toFixed(1)}×`;
    }
    // How far the picture moves on screen per 1% of focus point (see crop_style).
    function pxPerPercent(axis) {
      const W = box.clientWidth, H = box.clientHeight;
      const nw = pic.naturalWidth || W, nh = pic.naturalHeight || H;
      const s = Math.max(W / nw, H / nh);
      const over = axis === "x" ? nw * s - W : nh * s - H;
      const size = axis === "x" ? W : H;
      return ((A.zoom - 1) * size + A.zoom * over) / 100;
    }
    // One finger (or the mouse) drags; two fingers pinch to zoom.
    let drag = null, pinch = null;
    const touches = new Map();
    const gap = () => { const [a, b] = [...touches.values()]; return Math.hypot(a.x - b.x, a.y - b.y) || 1; };
    box.addEventListener("pointerdown", (e) => {
      touches.set(e.pointerId, { x: e.clientX, y: e.clientY });
      box.setPointerCapture(e.pointerId);
      box.classList.add("dragging");
      if (touches.size === 2) { drag = null; pinch = { d: gap(), zoom: A.zoom }; }
      else if (touches.size === 1) drag = { x: e.clientX, y: e.clientY };
    });
    box.addEventListener("pointermove", (e) => {
      if (!touches.has(e.pointerId)) return;
      touches.set(e.pointerId, { x: e.clientX, y: e.clientY });
      if (pinch && touches.size === 2) {
        A.zoom = Math.min(3, Math.max(1, pinch.zoom * gap() / pinch.d));
        return draw();
      }
      if (!drag) return;
      const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
      drag = { x: e.clientX, y: e.clientY };
      const kx = pxPerPercent("x"), ky = pxPerPercent("y");
      if (kx > 0.01) A.x = Math.min(100, Math.max(0, A.x - dx / kx));
      if (ky > 0.01) A.y = Math.min(100, Math.max(0, A.y - dy / ky));
      draw();
    });
    const endDrag = (e) => {
      touches.delete(e.pointerId);
      pinch = null;
      if (touches.size === 1) { const [t] = touches.values(); drag = { x: t.x, y: t.y }; return; }  // carry on with one finger
      drag = null;
      box.classList.remove("dragging");
    };
    box.addEventListener("pointerup", endDrag);
    box.addEventListener("pointercancel", endDrag);
    box.addEventListener("wheel", (e) => {
      e.preventDefault();
      A.zoom = Math.min(3, Math.max(1, A.zoom * Math.exp(-e.deltaY * 0.0015)));
      draw();
    }, { passive: false });
    zoomIn.addEventListener("input", () => { A.zoom = parseFloat(zoomIn.value); draw(); });
    $("[data-reset]", adj).addEventListener("click", () => { Object.assign(A, start); draw(); });
    $("[data-save]", adj).addEventListener("click", () => {
      adj.close();
      onSave({ id: A.id, x: +A.x.toFixed(2), y: +A.y.toFixed(2), zoom: +A.zoom.toFixed(3) });
    });
    return {
      open({ id, label, ratio, crop, reset }) {
        A = { id, x: crop.x, y: crop.y, zoom: crop.zoom };
        start = reset || { x: 50, y: 50, zoom: 1 };
        const w = Math.min(760, innerWidth * 0.86, innerHeight * 0.6 * ratio);
        box.style.width = `${w}px`;
        box.style.height = `${w / ratio}px`;
        $(".slot", adj).textContent = label || "";
        pic.src = `/img/preview/${id}`;
        draw();
        adj.showModal();
      },
    };
  }

  const Pages = {};

  /* ---------------------------------------------------------------- settings */
  Pages.settings = function () {
    aiProviders();
    comfyWorkflows();
    account();
    const form = $("#settings"), out = $("#result");
    // A photo folder has a path only: no key, no certificate box.
    const values = () => ({
      immich_url: !form.immich_url || form.immich_url.disabled ? null : form.immich_url.value.trim(),
      api_key: !form.api_key || form.api_key.disabled ? null : form.api_key.value.trim() || null,
      insecure: form.insecure ? form.insecure.checked : null,
      write_birthdays: form.write_birthdays ? form.write_birthdays.checked : null,
      user: form.user && !form.user.disabled ? form.user.value.trim() : null,
    });
    const show = (text, ok) => {
      out.hidden = false;
      out.textContent = text;
      out.className = `result ${ok ? "ok" : "error"}`;
    };
    form.source.addEventListener("change", () =>
      busy(form.source, async () => {
        await api("POST", "/api/settings", { source: form.source.value });
        location.reload();
      })
    );
    $("#test").addEventListener("click", (e) =>
      busy(e.target, async () => {
        e.target.textContent = "Testing…";
        try {
          const { data } = await api("POST", "/api/settings/test", values());
          show(data.message || `Connected to ${data.server} as ${data.user}. ${data.named_people} named people found.`, true);
        } catch (err) {
          show(`✗ ${err.message}`, false);
        }
      })
    );
    form.addEventListener("submit", (e) => {
      e.preventDefault();
      busy($("button[type=submit]", form), async () => {
        const { data } = await api("POST", "/api/settings", values());
        if (form.api_key) {
          form.api_key.value = "";
          form.api_key.placeholder = data.api_key_masked || form.api_key.placeholder;
        }
        show("Saved.", true);
        toast("Settings saved");
      });
    });
  };

  /* AI provider cards on the Settings page. */
  function aiProviders() {
    $$(".provider").forEach((form) => {
      const name = form.dataset.provider, out = $(".result", form);
      const show = (text, ok) => { out.hidden = false; out.textContent = text; out.className = `result ${ok ? "ok" : "error"}`; };
      const values = () => {
        const v = { enabled: form.enabled.checked, model: form.model.value.trim() };
        if (form.api_key && !form.api_key.disabled && form.api_key.value.trim()) v.api_key = form.api_key.value.trim();
        if (form.base_url && !form.base_url.disabled) v.base_url = form.base_url.value.trim();
        return v;
      };
      const save = async () => {
        const { data } = await api("PUT", `/api/ai/providers/${name}`, values());
        if (form.api_key) { form.api_key.value = ""; if (data.api_key_masked) form.api_key.placeholder = data.api_key_masked; }
        const badge = $(".badge", form);
        badge.textContent = data.ready ? "Ready" : data.enabled ? "On" : "Off";
        badge.classList.toggle("ok", data.ready);
        return data;
      };
      form.addEventListener("submit", (e) => {
        e.preventDefault();
        busy($("button[type=submit]", form), async () => { await save(); show("Saved.", true); });
      });
      $("[data-test]", form).addEventListener("click", (e) =>
        busy(e.target, async () => {
          e.target.textContent = "Testing…";
          await save();
          const { data } = await api("POST", `/api/ai/providers/${name}/test`);
          show(data.message, data.ok);
        })
      );
    });
  }

  /* ComfyUI workflows on the Settings page: which one does each job, model files, import. */
  function comfyWorkflows() {
    const box = $("#comfy-flows");
    if (!box) return;
    const esc = (t) => String(t ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
    const open = new Set();
    const status = (w, server) => {
      if (!server) return ["", "Not checked"];
      const c = w.check;
      if (c.ok) return ["ok", "Ready"];
      if (c.missing_nodes.length) return ["warn", `Needs ${c.missing_nodes.length} custom box${c.missing_nodes.length > 1 ? "es" : ""}`];
      const n = new Set(c.missing_files.map((f) => f.file)).size;
      return ["warn", `Needs ${n} model file${n > 1 ? "s" : ""}`];
    };
    const modelRows = (w, server) => {
      if (!w.models.length) return "";
      const missing = new Set(server ? w.check.missing_files.map((f) => f.file) : []);
      const rows = w.models.map((m) => {
        const st = !server ? "" : missing.has(m.file) ? `<span class="miss">Missing</span>` : `<span class="have">On the server</span>`;
        const alt = m.alt ? `<br><small>Or <a href="${esc(m.alt.url)}" rel="noreferrer">${esc(m.alt.file)}</a> (${esc(m.alt.size)}): ${esc(m.alt.why)}</small>` : "";
        return `<tr><td><a href="${esc(m.url)}" rel="noreferrer">${esc(m.file)}</a>${alt}</td><td>models/${esc(m.folder)}</td><td>${esc(m.size || "")}</td><td class="st">${st}</td></tr>`;
      }).join("");
      return `<h4>Model files</h4><table><thead><tr><th>File</th><th>Put it in</th><th>Size</th><th></th></tr></thead><tbody>${rows}</tbody></table>`;
    };
    const settingRows = (w) => {
      if (!w.settings || !w.settings.length) return "";
      const rows = w.settings.map((s) => {
        const opts = s.choices.includes(s.value) ? s.choices : [s.value, ...s.choices];
        const o = opts.map((c) => `<option value="${esc(c)}"${c === s.value ? " selected" : ""}>${esc(c)}${c === s.default ? " (workflow's own)" : ""}${!s.choices.includes(c) ? " — not on the server" : ""}</option>`).join("");
        return `<tr><td>${esc(s.title)}<br><small class="muted">${esc(s.input)}</small></td><td><select data-node="${esc(s.node)}" data-input="${esc(s.input)}" data-default="${esc(s.default)}">${o}</select></td></tr>`;
      }).join("");
      return `<h4>Settings on this server</h4><p class="muted small">Pick a file you already have, or move a model between the graphics card and the CPU. Saved for this server only.</p><table><tbody>${rows}</tbody></table>`;
    };
    const render = (data) => {
      const server = data.server === "ok";
      const byTask = {};
      data.workflows.forEach((w) => (byTask[w.task] = byTask[w.task] || []).push(w));
      const tasks = Object.entries(data.tasks).filter(([t]) => byTask[t]).map(([t, m]) => {
        const ws = byTask[t] || [];
        const o = ws.map((w) => `<option value="${esc(w.id)}"${w.id === m.workflow ? " selected" : ""}>${esc(w.name)}${server && !w.check.ok ? " (not ready)" : ""}</option>`).join("");
        return `<label>${esc(m.label)} <select data-task="${t}"${ws.length ? "" : " disabled"}>${o || "<option>None yet</option>"}</select><small class="muted">${esc(m.about)}</small></label>`;
      }).join("");
      const flows = data.workflows.map((w) => {
        const [cls, label] = status(w, server);
        const missingNodes = server && w.check.missing_nodes.length
          ? `<p class="miss small">Custom boxes this server doesn't have: ${w.check.missing_nodes.map(esc).join(", ")}. Install them in ComfyUI yourself (ComfyUI Manager) if you trust them: custom boxes run code on your server.</p>` : "";
        return `<details class="card comfy-flow" data-id="${esc(w.id)}"${open.has(w.id) ? " open" : ""}>
          <summary><h3>${esc(w.name)}</h3><span class="muted small">${esc(w.task_label)}${w.builtin ? "" : " · imported"}</span><span class="badge ${cls}">${label}</span></summary>
          <div class="body"><p class="small">${esc(w.about)}</p>
          <p class="muted small">${w.licence ? `Licence: ${esc(w.licence)}. ` : ""}${w.speed ? esc(w.speed) + "." : ""}</p>
          ${missingNodes}${modelRows(w, server)}${server ? settingRows(w) : ""}
          <div class="row"><a class="btn small" href="/api/comfyui/workflows/${encodeURIComponent(w.id)}.json" download>Download for ComfyUI</a>
          ${w.builtin ? "" : `<button type="button" class="btn small" data-del="${esc(w.id)}">${icon("trash")} Delete</button>`}</div></div></details>`;
      }).join("");
      const note = server ? "" : `<p class="banner warn small">${esc(data.error || "ComfyUI isn't set up yet.")} Workflows are checked against your server once it's switched on and its address is saved.</p>`;
      box.innerHTML = `${note}<div class="comfy-tasks">${tasks}</div>${flows}
        <div class="row"><button type="button" class="btn small" data-refresh>Check again</button></div>`;
    };
    const load = async (refresh) => {
      const { data } = await api("GET", `/api/comfyui/workflows${refresh ? "?refresh=1" : ""}`);
      render(data);
    };
    box.addEventListener("toggle", (e) => {
      const d = e.target.closest && e.target.closest(".comfy-flow");
      if (d) d.open ? open.add(d.dataset.id) : open.delete(d.dataset.id);
    }, true);
    box.addEventListener("change", async (e) => {
      const sel = e.target;
      try {
        if (sel.dataset.task) {
          render((await api("PUT", `/api/comfyui/tasks/${sel.dataset.task}`, { workflow: sel.value })).data);
          toast("Saved");
        } else if (sel.dataset.node) {
          const id = sel.closest(".comfy-flow").dataset.id;
          const value = sel.value === sel.dataset.default ? null : sel.value;
          render((await api("PUT", `/api/comfyui/workflows/${encodeURIComponent(id)}/settings`, { node: sel.dataset.node, input: sel.dataset.input, value })).data);
          toast("Saved");
        }
      } catch (err) { toast(err.message, "error"); }
    });
    box.addEventListener("click", (e) => {
      const b = e.target.closest("button");
      if (!b) return;
      if (b.dataset.refresh !== undefined) busy(b, () => load(true));
      if (b.dataset.del) busy(b, async () => {
        await api("DELETE", `/api/comfyui/workflows/${encodeURIComponent(b.dataset.del)}`);
        toast("Workflow deleted");
        await load(true);
      });
    });
    load(false).catch((err) => { box.innerHTML = `<p class="banner warn">${esc(err.message)}</p>`; });
    // Re-check when the ComfyUI provider card is saved or tested.
    const card = $('.provider[data-provider="comfyui"]');
    if (card) card.addEventListener("submit", () => setTimeout(() => load(true).catch(() => {}), 600));
    if (card) $("[data-test]", card).addEventListener("click", () => setTimeout(() => load(true).catch(() => {}), 1500));

    const form = $("#comfy-import");
    if (!form) return;
    const out = $(".result", form);
    form.addEventListener("submit", (e) => {
      e.preventDefault();
      busy($("button[type=submit]", form), async () => {
        const file = form.file.files[0];
        if (!file) throw new Error("Choose a workflow file.");
        if (!form.name.value.trim()) form.name.value = file.name.replace(/\.json$/i, "");
        const { data } = await api("POST", "/api/comfyui/workflows",
          { name: form.name.value.trim(), task: form.task.value, workflow: await file.text() });
        out.hidden = false;
        const c = data.check;
        out.className = `result ${!c || c.ok ? "ok" : "error"}`;
        out.textContent = !c ? "Imported. It will be checked once ComfyUI is set up."
          : c.ok ? "Imported, and your server has everything it needs."
          : `Imported, but your server is missing ${[...c.missing_nodes, ...new Set(c.missing_files.map((f) => f.file))].join(", ")}. See the workflow below.`;
        form.reset();
        open.add(data.workflow.id);
        await load(true);
      });
    });
  }

  /* Card-back art (ComfyUI) on the deck, Trump Cards and Pairs pages. */
  function backArt() {
    const box = $("#back-art");
    if (!box) return;
    const base = `/api/decks/${box.dataset.deck}`;
    const ta = $("[name=art_prompt]", box);
    let preset = null;
    $$("[data-art-preset]", box).forEach((b) => b.addEventListener("click", () => {
      ta.value = b.dataset.prompt;
      preset = b.dataset.artPreset;
      $$("[data-art-preset]", box).forEach((x) => x.classList.toggle("on", x === b));
    }));
    if (ta) ta.addEventListener("input", () => { preset = null; });
    const make = $("[data-art-make]", box);
    if (make) make.addEventListener("click", () => busy(make, async () => {
      if (ta.value.trim().length < 3) throw new Error("Describe the back, or pick an idea.");
      make.textContent = "Making…";
      const { data } = await api("POST", `${base}/back-art`, { prompt: ta.value.trim(), preset, mirror: $("[name=art_mirror]", box).checked });
      await follow(data, $(".progress", box));
      toast("New card back made");
      location.reload();
    }));
    box.addEventListener("click", (e) => {
      const pick = e.target.closest("[data-art]"), drop = e.target.closest("[data-art-del]");
      if (pick) busy(pick, async () => {
        await api("PUT", `${base}/options`, { back_style: "art", back_art: pick.dataset.art });
        location.reload();
      });
      if (drop) busy(drop, async () => {
        await api("DELETE", `${base}/ai/${drop.dataset.artDel}`);
        location.reload();
      });
    });
  }
  backArt();

  /* ---------------------------------------------------------------- people */
  Pages.people = function () {
    const list = $("#people");
    const sel = (body) => api("POST", `/api/calendars/${YEAR}/selection`, body);
    const count = () => {
      const all = $$(".person", list).filter((li) => !li.hidden);
      const on = all.filter((li) => $("input", li).checked);
      $("#count").textContent = `${on.length} of ${all.length} on the calendar`;
    };
    const mark = (li, on) => {
      $(".pick input", li).checked = on;
      li.classList.toggle("off", !on);
    };
    count();

    $$("[data-dismiss]").forEach((b) =>
      b.addEventListener("click", () =>
        busy(b, async () => {
          const id = b.closest("li").dataset.id;
          await api("PUT", `/api/people/${id}/dismissed`, { dismissed: b.dataset.dismiss === "1" });
          location.reload();
        })
      )
    );
    $$("[data-dismiss-all]").forEach((b) =>
      b.addEventListener("click", () =>
        busy(b, async () => {
          const ids = $$("li[data-id]", b.closest(".card")).map((li) => li.dataset.id);
          await api("PUT", "/api/people/dismissed", { ids, dismissed: b.dataset.dismissAll === "1" });
          location.reload();
        })
      )
    );

    list.addEventListener("change", async (e) => {
      const li = e.target.closest(".person");
      if (!li) return;
      if (e.target.closest(".pick")) {
        const on = e.target.checked;
        mark(li, on);
        count();
        try {
          await sel(on ? { include: [li.dataset.id] } : { exclude: [li.dataset.id] });
        } catch (err) {
          mark(li, !on);
          count();
          toast(err.message, "error");
        }
      } else if (e.target.closest(".groups-of")) {
        const ids = $$(".groups-of input:checked", li).map((i) => i.value);
        try {
          await api("PUT", `/api/people/${li.dataset.id}/groups`, { group_ids: ids });
          li.dataset.groups = ids.join(" ");
          $(".groups-of summary", li).textContent = `${ids.length} group${ids.length === 1 ? "" : "s"}`;
        } catch (err) {
          toast(err.message, "error");
        }
      }
    });

    $$("[data-all]").forEach((b) =>
      b.addEventListener("click", () =>
        busy(b, async () => {
          const on = b.dataset.all === "1";
          const lis = $$(".person", list).filter((li) => !li.hidden);
          const ids = lis.map((li) => li.dataset.id);
          await sel(on ? { include: ids } : { exclude: ids });
          lis.forEach((li) => mark(li, on));
          count();
        })
      )
    );

    // Groups: filter, bulk tick, rename, delete, create.
    $("#groups").addEventListener("click", async (e) => {
      const btn = e.target.closest("button");
      if (!btn) return;
      const g = btn.closest("[data-group]");
      if (btn.dataset.filter !== undefined) {
        $$("#groups .chip").forEach((c) => c.classList.toggle("on", c === btn));
        const f = btn.dataset.filter;
        $$(".person", list).forEach((li) => {
          li.hidden = f && !li.dataset.groups.split(" ").includes(f);
        });
        count();
      } else if (btn.dataset.groupSelect !== undefined) {
        busy(btn, async () => {
          const on = btn.dataset.groupSelect === "1";
          await sel({ group_id: g.dataset.group, selected: on });
          $$(".person", list)
            .filter((li) => li.dataset.groups.split(" ").includes(g.dataset.group))
            .forEach((li) => mark(li, on));
          count();
        });
      } else if (btn.dataset.groupRename !== undefined) {
        const old = $(".chip", g).textContent;
        const name = window.prompt("Rename group", old);
        if (!name || name === old) return;
        busy(btn, async () => {
          await api("PUT", `/api/groups/${g.dataset.group}`, { name });
          location.reload();
        });
      } else if (btn.dataset.groupDelete !== undefined) {
        if (!window.confirm(`Delete the group "${$(".chip", g).textContent}"? People stay; only the group goes.`)) return;
        busy(btn, async () => {
          await api("DELETE", `/api/groups/${g.dataset.group}`);
          location.reload();
        });
      }
    });
    $("#new-group").addEventListener("submit", (e) => {
      e.preventDefault();
      busy($("button", e.target), async () => {
        await api("POST", "/api/groups", { name: e.target.name.value.trim() });
        location.reload();
      });
    });
  };

  /* ---------------------------------------------------------------- calendar */
  Pages.calendar = function (activeJob) {
    const form = $("#options"), box = $("#progress");
    const optionValues = () => ({
      title: form.elements.title.value.trim(),
      photos: parseInt(form.photos.value, 10),
      monday_first: form.monday_first.value === "true",
      show_ages: form.show_ages.checked,
      cover: form.cover.checked,
      favourites_first: form.favourites_first.checked,
      album_prefix: form.album_prefix.value.trim(),
      filler: form.filler.value,
      filler_album: form.filler.value === "album" ? form.filler_album.value : null,
      format: form.format.value,
      ai_enabled: form.ai_enabled.checked,
    });
    const saveOptions = () => api("PUT", `/api/calendars/${YEAR}/options`, optionValues());

    // "Months without birthdays": the album picker shows (and loads) only for "album".
    let albumsLoaded = false;
    const loadAlbums = async () => {
      if (albumsLoaded) return;
      const sel = form.filler_album, current = sel.dataset.current;
      try {
        const { data } = await api("GET", "/api/albums");
        sel.innerHTML = "";
        sel.append(new Option("Choose an album…", ""));
        data.albums.forEach((a) => sel.append(new Option(`${a.name} (${a.count})`, a.id, false, a.id === current)));
        albumsLoaded = true;
      } catch (err) {
        toast(err.message, "error");
      }
    };
    const showAlbumRow = () => {
      const on = form.filler.value === "album";
      $("#filler-album-row").hidden = !on;
      if (on) loadAlbums();
    };
    form.filler.addEventListener("change", showAlbumRow);
    showAlbumRow();
    form.addEventListener("submit", (e) => {
      e.preventDefault();
      busy($("button[type=submit]", form), async () => {
        await saveOptions();
        toast("Options saved. Update the calendar to apply them.");
      });
    });

    const run = (btn, fresh) =>
      busy(btn, async () => {
        btn.textContent = "Working…";
        await saveOptions();
        const { data } = await api("POST", `/api/calendars/${YEAR}/generate`, { fresh });
        await follow(data, box);
        location.reload();
      });
    $("#generate").addEventListener("click", (e) => run(e.target, false));
    const fresh = $("#fresh");
    if (fresh)
      fresh.addEventListener("click", (e) => {
        if (window.confirm("Pick new photos for every month? Pinned photos stay.")) run(e.target, true);
      });
    if (activeJob && activeJob.kind === "generate") {
      const btn = $("#generate");
      busy(btn, async () => {
        await follow(activeJob, box);
        location.reload();
      });
    }
  };

  /* ---------------------------------------------------------------- month */
  /* ---- Reviewing together in a shared space (review.py): comments, votes, sign-off ---- */
  const SPACE = document.body.dataset.spaceId || null;
  const ROLE = document.body.dataset.spaceRole || null;
  const CAN_EDIT = ROLE !== "reviewer";

  /* A comments box (the _review.html macro). Returns null outside a space.
     show(target, item) points it at a month or card; item is the photo a vote would be for. */
  function reviewBox(box, onThread = () => {}) {
    if (!box || !SPACE) return null;
    const url = `/api/spaces/${SPACE}/review`;
    const list = $(".comments", box), form = $(".comment-form", box), voteBtn = $(".vote-this", box);
    let target = box.dataset.target, item = null, thread = null, seq = 0;
    const when = (iso) => new Date(iso).toLocaleString([], { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });

    function render(t) {
      if (t.target !== target) return;
      thread = t;
      $(".count", box).textContent = t.comments.length ? String(t.comments.length) : "";
      list.innerHTML = t.comments.length ? "" : `<li class="muted small">No comments yet.</li>`;
      t.comments.forEach((c) => {
        const li = document.createElement("li");
        li.innerHTML = `<div class="c-head"><b></b> <span class="muted small"></span>
          ${c.can_delete ? `<button type="button" class="mini" data-del="${c.id}" aria-label="Delete comment">${icon("trash")}</button>` : ""}</div><p></p>`;
        $("b", li).textContent = c.mine ? "You" : c.name;
        $(".c-head span", li).textContent = when(c.at);
        $("p", li).textContent = c.text;
        list.append(li);
      });
      if (voteBtn) {
        voteBtn.hidden = !item;
        const v = (item && t.votes[item]) || { count: 0, mine: false, names: [] };
        voteBtn.classList.toggle("on", v.mine);
        voteBtn.setAttribute("aria-pressed", v.mine ? "true" : "false");
        $("span", voteBtn).textContent = (v.mine ? "You'd keep this photo" : "Keep this photo") + (v.count ? ` · ${v.count}` : "");
        voteBtn.title = v.names.length ? `Keep: ${v.names.join(", ")}` : "Say you'd keep this photo";
      }
      onThread(t);
    }
    async function load() {
      const mine = ++seq;
      try {
        const t = (await api("GET", `${url}?target=${encodeURIComponent(target)}`)).data;
        if (mine === seq) render(t);
      } catch (e) { list.innerHTML = `<li class="muted small"></li>`; $("li", list).textContent = e.message; }
    }
    form.addEventListener("submit", (e) => {
      e.preventDefault();
      busy($("button", form), async () => {
        render((await api("POST", `${url}/comments`, { target, text: form.text.value })).data);
        form.reset();
      });
    });
    list.addEventListener("click", async (e) => {
      const b = e.target.closest("[data-del]");
      if (!b) return;
      try {
        render((await api("DELETE", `${url}/comments/${b.dataset.del}?target=${encodeURIComponent(target)}`)).data);
      } catch (err) { toast(err.message, "error"); }
    });
    async function vote(it, on) {
      try { render((await api("POST", `${url}/votes`, { target, item: it, on })).data); }
      catch (err) { toast(err.message, "error"); }
    }
    if (voteBtn) voteBtn.addEventListener("click", () => vote(item, !(thread && thread.votes[item] && thread.votes[item].mine)));
    // Someone else commented or signed off here: show it (live()).
    document.addEventListener("pf:review", (e) => { if (e.detail.some((t) => covers(t, target))) load(); });
    return {
      load, vote, render,
      get thread() { return thread; },
      get target() { return target; },
      show(t, it = null) {
        item = it;
        if (t === target && thread) { render(thread); return; }
        target = t; thread = null; box.dataset.target = t; list.innerHTML = ""; load();
      },
    };
  }

  const covers = (a, b) => !!a && !!b && (a === b || a.startsWith(b + ":") || b.startsWith(a + ":"));

  /* What this page shows, as an activity target (activity.py), or null. */
  function watching() {
    const p = location.pathname, q = new URLSearchParams(location.search);
    let m;
    if ((m = p.match(/^\/calendar\/(\d{4})\/month\/(\d+)$/))) return `cal:${m[1]}:${m[2]}`;
    if ((m = p.match(/^\/calendar\/(\d{4})(?:\/ai)?$/))) return `cal:${m[1]}`;
    if (p === "/calendar") return `cal:${q.get("year") || document.body.dataset.year}`;
    if ((m = p.match(/^\/cards\/([0-9a-f]{12})$/))) return `deck:${m[1]}`;
    if (p === "/cards") return "decks";
    if ((m = p.match(/^\/(perpetual|years|bday)\/([0-9a-f]{12})$/))) return `${m[1]}:${m[2]}`;
    if (p === "/photos") return "photos";
    if (p === "/people" || p === "/birthdays") return "people";
    return null;
  }

  /* In a space: "What's new", and keeping the page up to date while others work on it. */
  function live() {
    if (!SPACE || !document.body.dataset.seq) return;
    const url = `/api/spaces/${SPACE}/activity`;
    const dlg = $("#whats-new"), badge = $("#whats-new-n"), bar = $("#live-bar");
    const watch = watching();
    let since = parseInt(document.body.dataset.seq, 10), stale = null;

    function setBadge(n) {
      badge.textContent = String(n);
      badge.hidden = !n;
    }
    function row(e) {
      const li = document.createElement("li");
      if (e.new) li.className = "new";
      li.innerHTML = `<a><b></b> <span></span></a> <small class="muted"></small>`;
      $("a", li).href = e.url;
      $("b", li).textContent = e.name;
      $("span", li).textContent = e.text;
      $("small", li).textContent = e.ago;
      return li;
    }
    $("#whats-new-open").addEventListener("click", async () => {
      dlg.showModal();
      const list = $(".events", dlg);
      try {
        const { data } = await api("GET", url);
        list.innerHTML = data.events.length ? "" : `<li class="muted">Nothing yet. Changes, photos and comments show up here.</li>`;
        data.events.forEach((e) => list.append(row(e)));
        await api("POST", `${url}/seen`);
        setBadge(0);
      } catch (e) { list.innerHTML = `<li class="muted"></li>`; $("li", list).textContent = e.message; }
    });

    // Is the person in the middle of something? Then don't reload under them.
    const busyNow = () => !!document.querySelector("dialog[open]")
      || $$("textarea").some((t) => t.value.trim())
      || ["INPUT", "SELECT", "TEXTAREA"].includes(document.activeElement && document.activeElement.tagName)
      || $$(".progress").some((el) => !el.hidden)
      || !!document.querySelector(".busy");
    function tryReload() {
      if (!stale) return;
      if (!busyNow() && document.visibilityState === "visible") { location.reload(); return; }
      $("span", bar).textContent = `${stale.name} ${stale.text}.`;
      bar.hidden = false;
    }
    $("[data-reload]", bar).addEventListener("click", () => location.reload());

    let polling = false;
    async function poll() {
      if (polling || document.visibilityState !== "visible") return;
      polling = true;
      try {
        const { data } = await api("GET", `${url}?since=${since}`);
        since = data.seq;
        setBadge(data.unread);
        const reviews = data.events.filter((e) => e.kind === "review").map((e) => e.target);
        if (reviews.length) document.dispatchEvent(new CustomEvent("pf:review", { detail: reviews }));
        const changed = data.events.filter((e) => e.kind !== "review" && watch
          && (covers(e.target, watch) || (watch === "decks" && e.target.startsWith("deck"))));
        if (changed.length) { stale = changed.at(-1); tryReload(); }
      } catch (e) { /* offline for a moment: try again next time */ }
      finally { polling = false; }
    }
    setInterval(poll, 15000);
    setInterval(tryReload, 5000);
    document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible") poll(); });
  }
  live();

  Pages.month = function () {
    const root = $(".layout.month"), M = parseInt(root.dataset.month, 10);
    const base = `/api/calendars/${YEAR}/months/${M}`;
    const dlg = $("#picker"), frame = $("#pageframe"), big = $("#bigframe");
    const strip = $("#strip"), approveBtn = $("#approve");
    const MONTH_NAMES = ["January", "February", "March", "April", "May", "June", "July",
                         "August", "September", "October", "November", "December"];
    let working = false;

    /* Re-draw the page and photo strip from a month view returned by the API. */
    function show(view) {
      frame.src = frame.src.replace(/([?&])t=\d+/, "").replace("?bare=1", `?bare=1&t=${Date.now()}`);
      strip.innerHTML = "";
      view.photos.forEach((p, i) => {
        const li = document.createElement("li");
        li.className = (p.pinned ? "pinned" : "") + (p.crop ? " framed" : "");
        li.dataset.id = p.id;
        li.dataset.index = p.index;
        li.dataset.crop = JSON.stringify(p.crop);
        li.innerHTML = `<div class="ph"><img src="${p.thumb_url}" alt="Photo ${i + 1}">
          <span class="n">${i + 1}${p.ai ? icon("sparkle", "AI version") : ""}</span></div>
          <div class="acts"><button type="button" class="mini" data-cycle title="Next photo of the same person">${icon("cycle")} Next</button>
          <button type="button" class="mini pin${p.pinned ? " on" : ""}" data-pin title="${p.pinned ? "Unpin" : "Pin: keep through reshuffles"}" aria-label="${p.pinned ? "Unpin" : "Pin"}">${icon("pin")}</button>
          <button type="button" class="mini" data-swap title="Choose from a list" aria-label="Choose from a list">${icon("swap")}</button>
          <button type="button" class="mini" data-adjust title="Move and zoom this photo" aria-label="Move and zoom">${icon("move")}</button></div>`;
        strip.append(li);
      });
      setApproved(view.approved);
      if (review) review.load();   // the month changed: older sign-offs no longer count
    }

    function setApproved(on, state) {
      approveBtn.dataset.approved = on ? "1" : "0";
      approveBtn.classList.toggle("primary", !on);
      const next = approveBtn.dataset.next;
      approveBtn.innerHTML = icon("check") + " " + (on ? "Approved (undo)"
        : next ? "Approve and go to " + MONTH_NAMES[next - 1] : "Approve " + MONTH_NAMES[M - 1]);
      const chip = $(`[data-chip="${M}"]`);
      if (chip) {
        chip.classList.toggle("ok", on);
        chip.title = `${MONTH_NAMES[M - 1]} – ${on ? "approved" : "not checked yet"}`;
      }
      if (!on) unfinalised();
      if (state) updateCount(state);
    }

    function updateCount(state) {
      $("#approved-count").textContent = `${state.approved_count} of 12 months approved`;
      const fin = $("#finalize");
      if (fin) {
        fin.disabled = state.approved_count < 12;
        fin.title = fin.disabled ? "Approve every month first" : "Lock in the calendar and unlock export";
      }
    }

    /* Any edit un-finalises the calendar: swap the Export link back to the Finalise button. */
    function unfinalised() {
      const box = $(".final-status");
      if (!$(".badge.ok", box)) return;
      box.innerHTML = `<span id="approved-count" class="muted"></span>
        <button class="btn primary" id="finalize" disabled>Finalise calendar</button>`;
      $("#finalize").addEventListener("click", finalize);
      const n = $$(".mchip.ok").length;
      updateCount({ approved_count: n });
      toast("Changed: approve this month again, then finalise.");
    }

    async function edit(fn, spinnerText) {
      if (working) return;
      working = true;
      big.classList.add("busy");
      const sp = $(".spinner", big);
      sp.textContent = spinnerText || "Working…";
      sp.hidden = false;
      try {
        show(await fn());
      } catch (e) {
        toast(e.message, "error");
      } finally {
        working = false;
        big.classList.remove("busy");
        sp.hidden = true;
      }
    }

    const cycle = (index) =>
      edit(async () => (await api("POST", `${base}/cycle`, { index: parseInt(index, 10) })).data,
           "Finding another photo…");

    /* Make the photos on the rendered page clickable (same-origin iframe). */
    frame.addEventListener("load", () => {
      const doc = frame.contentDocument;
      if (!doc || !CAN_EDIT) return;
      const st = doc.createElement("style");
      st.textContent = `.collage img{cursor:pointer;transition:filter .15s}
        .collage img:hover{filter:brightness(1.12) saturate(1.1);outline:6px solid rgba(255,255,255,.9);outline-offset:-6px}`;
      doc.head.append(st);
      doc.querySelectorAll(".collage img").forEach((img, i) => {
        img.title = "Click for another photo";
        img.addEventListener("click", () => cycle(i));
      });
    });

    strip.addEventListener("click", (e) => {
      const btn = e.target.closest("button");
      if (!btn) return;
      const li = btn.closest("li");
      if (btn.dataset.vote !== undefined) review.vote(li.dataset.id, btn.getAttribute("aria-pressed") !== "true");
      else if (btn.dataset.cycle !== undefined) cycle(li.dataset.index);
      else if (btn.dataset.pin !== undefined)
        edit(async () => (await api("POST", `${base}/pin`,
          { asset_id: li.dataset.id, pinned: !li.classList.contains("pinned") })).data, "Saving…");
      else if (btn.dataset.swap !== undefined) openPicker(li.dataset.index);
      else if (btn.dataset.adjust !== undefined) openAdjust(li);
    });

    /* ---- Move & zoom: same shape as the photo's cell on the page. ---- */
    const adj = $("#adjust");
    const adjust = moveZoom(adj, (A) =>
      edit(async () => (await api("POST", `${base}/crop`,
        { asset_id: A.id, x: A.x, y: A.y, zoom: A.zoom })).data, "Saving…"));
    function openAdjust(li) {
      const index = parseInt(li.dataset.index, 10);
      let ratio = 4 / 3;
      const cell = frame.contentDocument && frame.contentDocument.querySelectorAll(".collage img")[index];
      if (cell) {
        const r = cell.getBoundingClientRect();
        if (r.width && r.height) ratio = r.width / r.height;
      }
      adjust.open({ id: li.dataset.id, label: `#${index + 1}`, ratio,
                    crop: JSON.parse(li.dataset.crop || "null") || { x: 50, y: 50, zoom: 1 } });
    }

    /* ---- In a space: hearts on photos, comments, and each person's sign-off ---- */
    const signBtn = $("#signoff"), status = $("#signoff-status");
    function hearts(t) {
      $$("li[data-id]", strip).forEach((li) => {
        const v = t.votes[li.dataset.id] || { count: 0, mine: false, names: [] };
        let b = $("[data-vote]", li);
        if (!b) {
          b = document.createElement("button");
          b.type = "button";
          b.className = "mini vote";
          b.dataset.vote = "";
          $(".ph", li).append(b);
        }
        b.classList.toggle("on", v.mine);
        b.setAttribute("aria-pressed", v.mine ? "true" : "false");
        b.innerHTML = icon("heart") + (v.count ? ` ${v.count}` : "");
        b.title = (v.mine ? "You'd keep this photo" : "Keep this photo") + (v.names.length ? ` (${v.names.join(", ")})` : "");
        b.setAttribute("aria-label", b.title);
      });
    }
    const andList = (names) => names.length < 3 ? names.join(" and ") : names.slice(0, -1).join(", ") + " and " + names.at(-1);
    function signed(t) {
      hearts(t);
      const s = t.signoff;
      if (!s) return;
      signBtn.classList.toggle("primary", !s.mine);
      $("span", signBtn).textContent = s.mine ? "You're happy (undo)" : `I'm happy with ${MONTH_NAMES[M - 1]}`;
      const happy = s.happy.map((n, i) => (i === 0 && s.mine ? "you" : n));
      let txt = `${s.count} of ${s.of} happy with ${MONTH_NAMES[M - 1]}`;
      if (happy.length) txt += `: ${andList(happy)}`;
      txt += ".";
      // The server lists the signed-in person first, so they're "you".
      if (s.count < s.of) txt += ` Waiting for ${andList(s.mine ? s.waiting : ["you", ...s.waiting.slice(1)])}.`;
      if (s.earlier.length) txt += ` ${andList(s.earlier)} were happy with an earlier version.`;
      status.textContent = txt;
    }
    const review = reviewBox($(".review-box"), signed);
    if (review) review.load();
    if (signBtn) signBtn.addEventListener("click", async () => {
      signBtn.disabled = true;
      try {
        const on = !(review.thread && review.thread.signoff && review.thread.signoff.mine);
        const { data } = await api("POST", `/api/spaces/${SPACE}/review/signoff`, { target: review.target, on });
        review.render(data);
        if (ROLE === "owner") setApproved(on, data.state);
        const next = signBtn.dataset.next;
        if (on && next) location.href = `/calendar/${YEAR}/month/${next}`;
        else if (on) toast(ROLE === "owner" ? "December approved." : "Thanks: you're happy with December.");
        if (ROLE === "owner") waitingFor();
      } catch (e) {
        toast(e.message, "error");
      } finally {
        signBtn.disabled = false;
      }
    });
    async function waitingFor() {
      const box = $("#waiting");
      if (!box) return;
      try {
        const { data } = await api("GET", `/api/spaces/${SPACE}/review/calendar/${YEAR}`);
        const rows = Object.entries(data.waiting).map(([n, ms]) => `${n} (${ms.length === 12 ? "every month" : ms.join(", ")})`);
        box.textContent = rows.length ? `Still to sign off: ${rows.join("; ")}.` : "Everyone is happy with every month.";
        box.hidden = false;
      } catch (e) { /* only a hint */ }
    }
    waitingFor();

    $("#reshuffle").addEventListener("click", () =>
      edit(async () => (await api("POST", `${base}/reshuffle`)).data, "Reshuffling…"));

    approveBtn.addEventListener("click", async () => {
      // Not busy(): that restores the old label, and setApproved() sets a new one.
      approveBtn.disabled = true;
      try {
        const on = approveBtn.dataset.approved !== "1";
        const { data } = await api("POST", `${base}/approve`, { approved: on });
        setApproved(on, data);
        const next = approveBtn.dataset.next;
        if (on && next && data.approved_count < 12) location.href = `/calendar/${YEAR}/month/${next}`;
        else if (on && data.approved_count === 12) toast("Every month approved. Finalise the calendar to unlock export.");
      } catch (e) {
        toast(e.message, "error");
      } finally {
        approveBtn.disabled = false;
      }
    });

    async function finalize() {
      const btn = $("#finalize");
      busy(btn, async () => {
        await api("POST", `/api/calendars/${YEAR}/finalize`, { finalized: true });
        location.href = `/exports?year=${YEAR}`;
      });
    }
    const fin = $("#finalize");
    if (fin) fin.addEventListener("click", finalize);

    document.addEventListener("keydown", (e) => {
      if (dlg.open || adj.open || /INPUT|SELECT|TEXTAREA/.test(document.activeElement.tagName)) return;
      if (e.key === "ArrowLeft" && $("#prev")) location.href = $("#prev").href;
      if (e.key === "ArrowRight" && $("#next")) location.href = $("#next").href;
    });
    // Swipe left or right on the page to change month: quick, mostly sideways, and not from the
    // screen edge (that's the browser's own back gesture) or inside something that scrolls sideways.
    let swipe = null;
    document.addEventListener("touchstart", (e) => {
      const t = e.touches[0];
      swipe = e.touches.length === 1 && !dlg.open && !adj.open && t.clientX > 24 && t.clientX < innerWidth - 24
        && !e.target.closest("input, select, textarea, table, .mchips")
        ? { x: t.clientX, y: t.clientY, at: Date.now() } : null;
    }, { passive: true });
    document.addEventListener("touchend", (e) => {
      if (!swipe) return;
      const t = e.changedTouches[0], dx = t.clientX - swipe.x, dy = t.clientY - swipe.y;
      const quick = Date.now() - swipe.at < 700;
      swipe = null;
      if (!quick || Math.abs(dx) < 80 || Math.abs(dy) > Math.abs(dx) * 0.5) return;
      const to = $(dx < 0 ? "#next" : "#prev");
      if (to) { document.body.classList.add(dx < 0 ? "leaving-left" : "leaving-right"); location.href = to.href; }
    }, { passive: true });

    async function openPicker(index, personId) {
      $(".slot", dlg).textContent = `#${parseInt(index, 10) + 1}`;
      const ul = $(".cands", dlg);
      ul.innerHTML = "<li class='muted'>Loading photos from Immich…</li>";
      if (!dlg.open) dlg.showModal();
      let data;
      try {
        const q = personId ? `?person_id=${encodeURIComponent(personId)}` : "";
        data = (await api("GET", `${base}/candidates${q}`)).data;
      } catch (err) {
        ul.innerHTML = "";
        toast(err.message, "error");
        return;
      }
      const tabs = $(".tabs", dlg);
      tabs.innerHTML = "";
      if (data.source === "people" || data.source === "featured") {
        data.people.forEach((p) => {
          const b = document.createElement("button");
          b.type = "button";
          b.className = "chip" + (p.id === data.person_id ? " on" : "");
          b.textContent = p.name;
          b.onclick = () => openPicker(index, p.id);
          tabs.append(b);
        });
      }
      $(".hint", dlg).textContent =
        data.source === "people" ? "Photos of this birthday person, favourites first. Click one to use it (it will be pinned)."
        : data.source === "featured" ? "Photos of the people this month features, favourites first. Click one to use it (it will be pinned)."
        : data.source === "album" ? "Photos from this month's album. Click one to use it."
        : "Favourites. Click one to use it.";
      ul.innerHTML = "";
      if (!data.candidates.length) ul.innerHTML = "<li class='muted'>No other photos found.</li>";
      data.candidates.forEach((c) => {
        const li = document.createElement("li");
        const b = document.createElement("button");
        b.type = "button";
        b.title = c.favourite ? "Favourite" : "";
        b.innerHTML = `<img src="${c.thumb_url}" alt="" loading="lazy">${c.favourite ? "<span>★</span>" : ""}`;
        b.onclick = () => {
          dlg.close();
          edit(async () => (await api("POST", `${base}/swap`,
            { index: parseInt(index, 10), asset_id: c.id })).data, "Saving…");
        };
        li.append(b);
        ul.append(li);
      });
    }
  };

  /* ---------------------------------------------------------------- AI enhancements */
  Pages.ai = function (presets, catalogue) {
    const sharpen = $("#sharpen");
    if (sharpen) sharpen.addEventListener("click", () => busy(sharpen, async () => {
      sharpen.textContent = "Sharpening…";
      const { data } = await api("POST", `/api/calendars/${YEAR}/ai/sharpen`, {});
      const job = await follow(data, $("#print-check .progress"));
      const r = job.result || {};
      toast(`Sharpened ${r.made} version${r.made === 1 ? "" : "s"} for print` + (r.failed ? `, ${r.failed} failed` : ""));
      location.reload();
    }));
    const fillBox = $("#fill-check");
    if (fillBox) {
      const runFill = (btn, assets) => busy(btn, async () => {
        btn.textContent = "Filling…";
        const { data } = await api("POST", `/api/calendars/${YEAR}/ai/fill`, assets ? { assets } : {});
        const job = await follow(data, $(".progress", fillBox));
        const r = job.result || {};
        toast(`Filled ${r.made} photo${r.made === 1 ? "" : "s"} to fit` + (r.failed ? `, ${r.failed} failed` : ""));
        location.reload();
      });
      const all = $("#fill-all");
      if (all) all.addEventListener("click", () => runFill(all, null));
      fillBox.addEventListener("click", (e) => {
        const one = e.target.closest("[data-fill-one]"), pick = e.target.closest("[data-fill-choose]");
        if (one) runFill(one, [one.dataset.fillOne]);
        if (pick) busy(pick, async () => {
          const asset = pick.closest("[data-asset]").dataset.asset;
          const vid = pick.dataset.fillChoose || pick.dataset.prev || null;
          await api("POST", `/api/calendars/${YEAR}/ai/choose`, { asset_id: asset, variant_id: vid });
          location.reload();
        });
      });
    }
    const sel = new Set();
    const form = $("#new-set");
    const update = () => {
      $("#sel-count").textContent = sel.size ? `${sel.size} photo${sel.size === 1 ? "" : "s"} selected` : "No photos selected";
      const prov = catalogue[form.querySelector("[name=provider]").value];
      const n = sel.size * parseInt(form.querySelector("[name=variants]").value, 10);
      $("#estimate").textContent = prov && sel.size
        ? (prov.price ? `≈ $${(n * prov.price).toFixed(2)} for ${n} image${n === 1 ? "" : "s"}` : `${n} image${n === 1 ? "" : "s"}, free (local)`)
        : "";
    };
    $$("#picker .pick").forEach((label) => {
      const box = $("input", label);
      box.addEventListener("change", () => {
        (box.checked ? sel.add(box.value) : sel.delete(box.value));
        label.classList.toggle("on", box.checked);
        update();
      });
    });
    form.querySelector("[name=provider]").addEventListener("change", update);
    form.querySelector("[name=variants]").addEventListener("change", update);
    $("#clear-sel").addEventListener("click", () => {
      sel.clear();
      $$("#picker .pick").forEach((l) => { $("input", l).checked = false; l.classList.remove("on"); });
      update();
    });
    $$("[data-preset]").forEach((b) => b.addEventListener("click", () => {
      const p = presets[parseInt(b.dataset.preset, 10)];
      form.querySelector("[name=prompt]").value = p.prompt;
      const name = form.querySelector("[name=name]");
      if (!name.value.trim()) name.value = p.name;
    }));
    $("#create-set").addEventListener("click", (e) => busy(e.target, async () => {
      if (!sel.size) throw new Error("Pick at least one photo first.");
      await api("POST", `/api/calendars/${YEAR}/ai/sets`, {
        name: form.querySelector("[name=name]").value.trim(),
        prompt: form.querySelector("[name=prompt]").value.trim(),
        provider: form.querySelector("[name=provider]").value,
        variants: parseInt(form.querySelector("[name=variants]").value, 10),
        photos: [...sel],
      });
      location.reload();
    }));

    $$(".set").forEach((card) => {
      const id = card.dataset.set, base = `/api/calendars/${YEAR}/ai/sets/${id}`;
      const gen = $("[data-generate]", card);
      gen.addEventListener("click", () => {
        const n = parseInt(card.dataset.count, 10), price = parseFloat(card.dataset.price);
        const label = catalogue[card.dataset.provider].label;
        if (card.dataset.where === "cloud" && !window.confirm(
          `Send ${card.querySelectorAll(".set-row").length} photo(s) to ${label} to make ${n} new image(s)` +
          (price ? ` (about $${(n * price).toFixed(2)})` : "") + "?")) return;
        busy(gen, async () => {
          gen.textContent = "Generating…";
          const { data } = await api("POST", `${base}/generate`);
          const job = await follow(data, $(".progress", card));
          const r = job.result || {};
          toast(`Made ${r.made} new version${r.made === 1 ? "" : "s"}` + (r.failed ? `, ${r.failed} photo(s) failed` : ""));
          location.reload();
        });
      });
      $("[data-delete]", card).addEventListener("click", (e) => {
        if (!window.confirm("Delete this set and the AI versions it made? Photos in the calendar go back to the originals.")) return;
        busy(e.target, async () => { await api("DELETE", base); location.reload(); });
      });
      $("[data-save-prompt]", card).addEventListener("click", (e) => busy(e.target, async () => {
        await api("PUT", base, { prompt: $("[data-prompt]", card).value.trim() });
        toast("Prompt saved. Generate again to use it.");
      }));
      $$(".set-row", card).forEach((row) => {
        $$("[data-choose]", row).forEach((b) => b.addEventListener("click", async () => {
          try {
            await api("POST", `/api/calendars/${YEAR}/ai/choose`,
              { asset_id: row.dataset.asset, variant_id: b.dataset.choose || null });
            $$("[data-choose]", row).forEach((x) => x.classList.toggle("chosen", x === b));
            toast(b.dataset.choose ? "Using the AI version in the calendar." : "Using the original photo.");
          } catch (err) {
            toast(err.message, "error");
          }
        }));
      });
    });
    update();
  };

  /* ---------------------------------------------------------------- exports */
  Pages.exports = function () {
    const box = $("#progress");
    $$("[data-printer]").forEach((b) =>
      b.addEventListener("click", () =>
        busy(b, async () => {
          b.textContent = "Making PDF…";
          const { data } = await api("POST", `/api/calendars/${YEAR}/export`, { printer: b.dataset.printer, format: b.dataset.format });
          const job = await follow(data, $("#pr-progress"));
          toast(`Saved ${job.result.files.join(" and ")}`);
          location.reload();
        })
      )
    );
    $$("[data-vistaprint]").forEach((b) =>
      b.addEventListener("click", () =>
        busy(b, async () => {
          b.textContent = "Building pack…";
          const st = $("#vp-stickers");
          const { data } = await api("POST", `/api/calendars/${YEAR}/vistaprint`, { format: b.dataset.vistaprint, stickers: !!(st && st.checked) });
          const job = await follow(data, $("#vp-progress"));
          const miss = Object.keys(job.result.sticker_errors || {});
          toast(`Saved ${job.result.files.join(" and ")}${miss.length ? ` (no sticker for ${miss.join(", ")})` : ""}`);
          location.reload();
        })
      )
    );
    $$("[data-export]").forEach((b) =>
      b.addEventListener("click", () =>
        busy(b, async () => {
          b.textContent = "Exporting…";
          const { data } = await api("POST", `/api/calendars/${YEAR}/export`, { pdf: b.dataset.export === "pdf" });
          const job = await follow(data, box);
          toast(`Saved ${job.result.files.join(" and ")}`);
          location.reload();
        })
      )
    );
  };

  /* ---------------------------------------------------------------- card decks */
  Pages.cards = function () {
    $("#new-deck").addEventListener("submit", (e) => {
      e.preventDefault();
      busy($("button", e.target), async () => {
        const { data } = await api("POST", "/api/decks",
          { name: e.target.name.value.trim(), kind: e.target.kind.value });
        location.href = `/cards/${data.id}`;
      });
    });
  };

  /* AI looks for deck cards (both deck pages): versions strip, one-card and whole-deck forms. */
  function deckAI(dlg, base, getV, setV, onChanged) {
    const V0 = getV();
    if (!V0.ai) return { show() {} };
    const asset = (cid) => {
      const V = getV();
      return cid === "BACK" ? V.options.back_photo : ((V.cards.find((c) => c.id === cid) || {}).asset);
    };
    const cloudOK = (provider, n) => {
      const m = getV().ai.catalogue[provider];
      if (m.where !== "cloud") return true;
      const cost = m.price ? ` (about $${(n * m.price).toFixed(2)})` : "";
      return window.confirm(`Send ${n === 1 ? "this photo" : `${n} photos`} to ${m.label} to make ${n} new image${n === 1 ? "" : "s"}${cost}?`);
    };
    function fillForm(form, presets) {
      const sel = form.preset, txt = form.prompt;
      sel.innerHTML = presets.map((p) => `<option value="${p.key}">${p.name}</option>`).join("") +
        `<option value="">Your own prompt</option>`;
      const sync = () => {
        const p = presets.find((x) => x.key === sel.value);
        if (p) txt.value = p.prompt;
        else if (presets.some((x) => x.prompt === txt.value)) txt.value = "";
        estimate(form);
      };
      sel.onchange = sync;
      sync();
    }
    function estimate(form, n) {
      const m = getV().ai.catalogue[form.provider.value];
      const k = (n || 1) * (form.variants ? parseInt(form.variants.value, 10) : 1);
      $(".ai-est", form).textContent = m.price ? `≈ $${(k * m.price).toFixed(2)} for ${k} image${k === 1 ? "" : "s"}` : `${k} image${k === 1 ? "" : "s"}, free (local)`;
    }
    async function run(form, cards) {
      const n = cards.length * (form.variants ? parseInt(form.variants.value, 10) : 1);
      if (!form.prompt.value.trim()) throw new Error("Write a prompt first.");
      if (!cloudOK(form.provider.value, n)) return null;
      const { data } = await api("POST", `${base}/ai`, {
        cards, prompt: form.prompt.value.trim(), provider: form.provider.value,
        variants: form.variants ? parseInt(form.variants.value, 10) : 1, preset: form.preset.value || null });
      const job = await follow(data, $(".progress", form));
      const r = job.result || {};
      toast(`Made ${r.made} AI version${r.made === 1 ? "" : "s"}` + (r.failed ? `; ${r.failed} card(s) failed: ${Object.values(r.errors)[0]}` : ""),
            r.failed && !r.made ? "error" : "ok");
      return job;
    }

    /* one card, inside the card dialog */
    const panel = dlg && $(".cd-ai", dlg);
    let cur = null;
    async function choose(body, method = "PUT", url = `${base}/ai/choose`) {
      try {
        setV((await api(method, url, body)).data);
        onChanged(cur);
        show(cur);
      } catch (err) { toast(err.message, "error"); }
    }
    function show(cid) {
      if (!panel) return;
      cur = cid;
      const V = getV(), a = asset(cid);
      panel.hidden = !a;
      if (!a) return;
      const list = (V.ai.variants[cid] || []).filter((v) => v.asset === a), chosen = V.ai.chosen[cid];
      const strip = $(".ai-versions", panel);
      strip.innerHTML = list.length ? `<button type="button" class="ai-v${list.some((v) => v.id === chosen) ? "" : " current"}" data-v="">Original</button>` +
        list.map((v) => `<span class="ai-v-wrap"><button type="button" class="ai-v${v.id === chosen ? " current" : ""}" data-v="${v.id}" title="${v.preset || "Own prompt"} · ${v.provider}"><img src="${v.thumb_url}" alt="AI version"></button><button type="button" class="ai-x" data-del="${v.id}" aria-label="Delete this version">✕</button></span>`).join("")
        : `<p class="muted small">No AI versions of this ${cid === "BACK" ? "back photo" : "card's photo"} yet.</p>`;
      if (list.length) panel.open = true;
      const form = $(".ai-form", panel);
      if (form) fillForm(form, cid === "BACK" ? V.ai.presets.back : V.ai.presets.cards);
    }
    if (panel) {
      $(".ai-versions", panel).addEventListener("click", (e) => {
        const del = e.target.closest("[data-del]"), b = e.target.closest("[data-v]");
        if (del) {
          if (window.confirm("Delete this AI version?")) choose(undefined, "DELETE", `${base}/ai/${del.dataset.del}`);
        } else if (b) choose({ card: cur, variant: b.dataset.v || null });
      });
      const form = $(".ai-form", panel);
      if (form) {
        form.provider.addEventListener("change", () => estimate(form));
        form.variants.addEventListener("change", () => estimate(form));
        form.addEventListener("submit", (e) => {
          e.preventDefault();
          busy($("button.btn", form), async () => {
            const job = await run(form, [cur]);
            if (!job) return;
            setV((await api("GET", base)).data);
            onChanged(cur);
            show(cur);
          });
        });
      }
    }

    /* every card */
    const whole = $("#deck-ai .ai-form");
    if (whole) {
      const photoCards = () => getV().cards.filter((c) => c.asset && c.photo !== false).map((c) => c.id);
      fillForm(whole, V0.ai.presets.cards);
      const est = () => estimate(whole, photoCards().length);
      whole.preset.addEventListener("change", est);
      whole.provider.addEventListener("change", est);
      est();
      whole.addEventListener("submit", (e) => {
        e.preventDefault();
        busy($("button.btn", whole), async () => { if (await run(whole, photoCards())) location.reload(); });
      });
    }
    if (V0.job && V0.job.kind === "deck-ai") follow(V0.job, $(".progress", whole || panel || document.body))
      .then(() => location.reload()).catch((err) => toast(err.message, "error"));
    return { show };
  }

  /* Shared by both deck pages: people, make/update, rename/delete, print. */
  function deckCommon(getV, base, saved) {
    let V = getV();
    /* ---- people ---- */
    let people = V.people.slice();
    const plist = $("#deck-people");
    const savePeople = async () => {
      $("#people-count").textContent = `${people.length} chosen`;
      $$(".person", plist).forEach((li) => {
        const on = people.includes(li.dataset.id);
        li.classList.toggle("off", !on);
        $("input", li).checked = on;
      });
      try {
        await api("PUT", `${base}/people`, { people });
        if (V.generated_at) saved();
      } catch (err) { toast(err.message, "error"); }
    };
    plist.addEventListener("change", (e) => {
      const id = e.target.value;
      people = e.target.checked ? [...people.filter((p) => p !== id), id] : people.filter((p) => p !== id);
      savePeople();
    });
    $$("[data-add-group]").forEach((b) => b.addEventListener("click", () => {
      const ids = $$(".person", plist).filter((li) => li.dataset.groups.split(" ").includes(b.dataset.addGroup))
        .map((li) => li.dataset.id).filter((id) => !people.includes(id));
      if (!ids.length) return toast("Everyone in that group is already ticked.");
      people.push(...ids);
      savePeople();
    }));
    $("[data-deck-all]").addEventListener("click", () => { people = []; savePeople(); });
    $("#people-filter").addEventListener("input", (e) => {
      const q = e.target.value.trim().toLowerCase();
      $$(".person", plist).forEach((li) => { li.hidden = q && !li.dataset.name.includes(q); });
    });

    /* ---- make / update ---- */
    const box = $("#progress");
    const run = (btn, fresh) => busy(btn, async () => {
      btn.textContent = "Working…";
      const { data } = await api("POST", `${base}/generate`, { fresh });
      const job = await follow(data, box);
      const miss = (job.result && job.result.no_photos) || [];
      if (miss.length) toast(`No photos found for ${miss.join(", ")}.`, "error");
      location.reload();
    });
    $("#generate").addEventListener("click", (e) => run(e.currentTarget, false));
    const fresh = $("#fresh");
    if (fresh) fresh.addEventListener("click", (e) => {
      const q = V.kind === "trumps" ? "New photos and new stats for every card? Pinned photos and values you typed stay."
        : "Pick new photos for every card? Pinned cards keep theirs.";
      if (window.confirm(q)) run(e.currentTarget, true);
    });
    if (V.job && V.job.kind === "deck") busy($("#generate"), async () => { await follow(V.job, box); location.reload(); });

    /* ---- rename / delete ---- */
    $("#rename").addEventListener("click", (e) => {
      const name = window.prompt("Rename deck", V.name);
      if (!name || name.trim() === V.name) return;
      busy(e.currentTarget, async () => { await api("PUT", `${base}/name`, { name: name.trim() }); location.reload(); });
    });
    $("#delete-deck").addEventListener("click", (e) => {
      if (!window.confirm(`Delete the deck "${V.name}"? Its exported PDFs stay in /output.`)) return;
      busy(e.currentTarget, async () => { await api("DELETE", base); location.href = "/cards"; });
    });

    /* ---- print ---- */
    const exportJob = (btn, body, label) => busy(btn, async () => {
      btn.textContent = label;
      const { data } = await api("POST", `${base}/export`, body);
      const job = await follow(data, $("#ex-progress"));
      toast(`Saved ${job.result.files.join(" and ")}`);
      location.reload();
    });
    const home = $("#home-print");
    if (home) {
      const modeShown = () => { $(".duplex-only", home).hidden = home.mode.value !== "duplex"; };
      home.addEventListener("change", modeShown);
      modeShown();
      home.addEventListener("submit", (e) => {
        e.preventDefault();
        exportJob($("button.primary", home), {
          layout: "home", paper: home.paper.value, mode: home.mode.value, test_page: home.test_page.checked,
          offset_x: parseFloat(home.offset_x.value) || 0, offset_y: parseFloat(home.offset_y.value) || 0,
        }, "Making PDF…");
      });
      $("#printer-pdf").addEventListener("click", (e) => exportJob(e.currentTarget, { layout: "printer" }, "Making PDF…"));
      const leaflet = $("#leaflet-pdf");
      if (leaflet) leaflet.addEventListener("click", (e) => exportJob(e.currentTarget, { layout: "leaflet" }, "Making PDF…"));
      $("#images-zip").addEventListener("click", (e) => exportJob(e.currentTarget, { layout: "images" }, "Drawing cards…"));
      const csv = $("#stats-csv");
      if (csv) csv.addEventListener("click", (e) => exportJob(e.currentTarget, { layout: "csv" }, "Saving…"));
    }
    if (V.job && V.job.kind === "deck-export" && $("#ex-progress"))
      follow(V.job, $("#ex-progress")).then(() => location.reload()).catch((err) => toast(err.message, "error"));

    return { people: () => people };
  }

  Pages.deck = function (V) {
    const base = `/api/decks/${V.id}`;
    const SYM = { S: "♠", H: "♥", D: "♦", C: "♣" };
    const short = (cid) => cid.startsWith("JK") ? `Joker ${cid.slice(2)}` : cid.slice(0, -1) + SYM[cid.slice(-1)];
    const card = (cid) => V.cards.find((c) => c.id === cid);
    const bust = (url) => `${url}?t=${Date.now()}`;
    const saved = (msg) => toast(msg || "Saved. Update the deck to use it.");

    /* ---- the card grid ---- */
    function refreshTile(cid) {
      const t = $(`.ctile[data-cid="${cid}"]`);
      if (!t) return;
      $("iframe", t).src = bust(cid === "BACK" ? V.back_url : card(cid).preview_url);
      if (cid === "BACK") return;
      const c = card(cid);
      t.classList.toggle("pinned", c.pinned);
      t.classList.toggle("chosen", c.chosen);
      t.title = c.name + (c.photo && c.person_name ? `: ${c.person_name}` : "");
      $(".who", t).textContent = c.photo ? (c.person_name || "—").split(" ")[0] : " ";
    }
    $$(".ctile").forEach((t) => t.addEventListener("click", () => openCard(t.dataset.cid)));

    const common = deckCommon(() => V, base, saved);

    /* ---- ranks and suits ---- */
    const rules = $("#rules");
    rules.addEventListener("change", async () => {
      const rank = {}, suit = {};
      $$("select", rules).forEach((s) => {
        const [kind, key] = s.name.split("-");
        if (s.value) (kind === "rank" ? rank : suit)[key] = [s.value];
      });
      try {
        await api("PUT", `${base}/rules`, { rank, suit });
        saved(V.generated_at ? null : "Saved.");
      } catch (err) { toast(err.message, "error"); }
    });

    /* ---- options ---- */
    const opts = $("#options");
    opts.addEventListener("submit", (e) => {
      e.preventDefault();
      busy($("button", opts), async () => {
        await api("PUT", `${base}/options`, {
          size: opts.size.value, face_style: opts.face_style.value, show_names: opts.show_names.checked,
          back_style: opts.back_style.value, back_colour: opts.back_colour.value, back_title: opts.back_title.value.trim(),
        });
        location.reload();
      });
    });

    /* ---- one card: person, photo, pin, move & zoom ---- */
    const dlg = $("#card-dlg"), sel = $(".cd-person", dlg), cands = $(".cands", dlg);
    const cardReview = reviewBox($(".review-box", dlg));
    const names = Object.fromEntries($$("option", sel).filter((o) => o.value).map((o) => [o.value, o.textContent]));
    let cur = null, working = false;
    const adjust = moveZoom($("#adjust"), (A) => change({ crop: { x: A.x, y: A.y, zoom: A.zoom } }));
    const ai = deckAI(dlg, base, () => V, (nv) => { V = nv; }, (cid) => { refreshTile(cid); showCard(); });

    async function change(body, method = "PUT", url = null) {
      if (working) return;
      working = true;
      dlg.classList.add("busy");
      try {
        V = (await api(method, url || `${base}/cards/${cur}`, body)).data;
        refreshTile(cur);
        showCard();
        ai.show(cur);
      } catch (err) {
        toast(err.message, "error");
      } finally {
        working = false;
        dlg.classList.remove("busy");
      }
    }

    function showCard() {
      const back = cur === "BACK", c = back ? null : card(cur);
      $(".cd-title", dlg).textContent = back ? "Card back" : c.name;
      $("iframe", dlg).src = bust(back ? V.back_url : c.preview_url);
      $(".cd-back", dlg).hidden = !back;
      $(".cd-face", dlg).hidden = back || !c.photo;
      $(".cd-nophoto", dlg).hidden = back || c.photo;
      $(".cd-photos", dlg).hidden = !back && !c.photo;
      const now = back ? V.options.back_photo : c.asset;
      if (cardReview) cardReview.show(`deck:${V.id}:${cur}`, now || null);
      $$("button", cands).forEach((b) => b.classList.toggle("current", b.dataset.id === now));
      if (back || !c.photo) return;
      sel.value = c.chosen ? c.person : "";
      $(".cd-note", dlg).textContent = c.chosen ? "You chose this person; updating the deck keeps them here."
        : c.person_name ? `Now ${c.person_name}. Choose someone to fix this card to them.` : "";
      const pin = $("[data-pin]", dlg);
      pin.classList.toggle("on", c.pinned);
      $("span", pin).textContent = c.pinned ? "Pinned" : "Pin";
      pin.title = c.pinned ? "Unpin: let the photo change when the deck is updated" : "Keep this photo when the deck is updated";
      $("[data-adjust]", dlg).disabled = $("[data-cycle]", dlg).disabled = !c.asset;
    }

    async function loadPhotos(personId) {
      cands.innerHTML = "<li class='muted'>Loading photos from Immich…</li>";
      const tabs = $(".tabs", dlg);
      tabs.innerHTML = "";
      let data;
      try {
        const q = personId ? `?person_id=${encodeURIComponent(personId)}` : "";
        data = (await api("GET", `${base}/cards/${cur}/candidates${q}`)).data;
      } catch (err) {
        cands.innerHTML = "";
        return toast(err.message, "error");
      }
      $(".cd-who", dlg).textContent = names[data.person_id] || "…";
      if (cur === "BACK") {
        const ids = [...new Set([...common.people(), ...V.cards.map((c) => c.person).filter(Boolean)])];
        ids.filter((id) => names[id]).forEach((id) => {
          const b = document.createElement("button");
          b.type = "button";
          b.className = "chip" + (id === data.person_id ? " on" : "");
          b.textContent = names[id];
          b.onclick = () => loadPhotos(id);
          tabs.append(b);
        });
      }
      cands.innerHTML = data.candidates.length ? "" : "<li class='muted'>No photos found.</li>";
      data.candidates.forEach((c) => {
        const li = document.createElement("li");
        const b = document.createElement("button");
        b.type = "button";
        b.className = c.current ? "current" : "";
        b.dataset.id = c.id;
        b.title = c.used_on ? `Already on the ${c.used_on}` : c.current ? "On this card now" : "Use this photo";
        b.innerHTML = `<img src="${c.thumb_url}" alt="" loading="lazy">${c.favourite ? "<span>★</span>" : ""}` +
          (c.used_on ? `<em>${c.used_on}</em>` : "");
        b.onclick = async () => {
          // A photo of someone not on this card yet puts them on it too.
          const other = cur !== "BACK" && data.person_id !== card(cur).person;
          await change(other ? { person: data.person_id, asset: c.id } : { asset: c.id });
          if (cur === "BACK") refreshBackOption();
        };
        li.append(b);
        cands.append(li);
      });
    }

    function refreshBackOption() {
      const o = $("option[value=photo]", opts.back_style);
      o.disabled = !V.options.back_photo;
      opts.back_style.value = V.options.back_style;
    }

    function openCard(cid) {
      cur = cid;
      showCard();
      const c = cid === "BACK" ? null : card(cid);
      if (cid === "BACK" || c.photo) loadPhotos(c ? c.person : null);
      ai.show(cid);
      if (!dlg.open) dlg.showModal();
    }

    sel.addEventListener("change", async () => {
      await change({ person: sel.value || null });
      if (sel.value) loadPhotos(sel.value);
    });
    $("[data-cycle]", dlg).addEventListener("click", () => change(undefined, "POST", `${base}/cards/${cur}/cycle`));
    $("[data-pin]", dlg).addEventListener("click", () => change({ pinned: !card(cur).pinned }));
    $("[data-pattern]", dlg).addEventListener("click", async () => {
      await change({ back_style: "pattern" }, "PUT", `${base}/options`);
      refreshBackOption();
    });
    $("[data-adjust]", dlg).addEventListener("click", () => {
      const c = card(cur);
      const doc = $("iframe", dlg).contentDocument, art = doc && doc.querySelector(".art");
      let ratio = 63.5 / 88.9;
      if (art) {
        const r = art.getBoundingClientRect();
        if (r.width && r.height) ratio = r.width / r.height;
      }
      adjust.open({ id: c.asset, label: c.name, ratio, crop: c.crop || { x: 50, y: 35, zoom: 1 },
                    reset: { x: 50, y: 35, zoom: 1 } });
    });
  };

  /* ---------------------------------------------------------------- Pairs */
  Pages.pairs = function (V) {
    const base = `/api/decks/${V.id}`;
    const bust = (url) => `${url}?t=${Date.now()}`;
    const saved = (msg) => toast(msg || "Saved. Update the deck to use it.");
    const find = (cid) => {
      for (const p of V.pairs) for (const c of p.cards) if (c.cid === cid) return { p, c };
      return null;
    };
    const common = deckCommon(() => V, base, saved);

    function refreshTile(cid) {
      const t = $(`.ctile[data-cid="${cid}"]`);
      if (!t) return;
      if (cid === "BACK") { $("iframe", t).src = bust(V.back_url); return; }
      const f = find(cid);
      if (!f) return;
      $("iframe", t).src = bust(f.c.preview_url);
      t.closest(".pair").classList.toggle("pinned", f.p.pinned);
    }
    $$(".ctile").forEach((t) => t.addEventListener("click", () => openCard(t.dataset.cid)));

    /* ---- options ---- */
    const opts = $("#options");
    opts.addEventListener("submit", (e) => {
      e.preventDefault();
      busy($("button", opts), async () => {
        await api("PUT", `${base}/options`, {
          pair_kind: opts.pair_kind.value, pairs: opts.pairs.value ? parseInt(opts.pairs.value, 10) : null,
          size: opts.size.value, show_names: opts.show_names.checked, show_years: opts.show_years.checked,
          rules_card: opts.rules_card.checked, colour: opts.colour.value, back_style: opts.back_style.value,
          back_colour: opts.back_colour.value, back_title: opts.back_title.value.trim(),
        });
        location.reload();
      });
    });

    /* ---- one card ---- */
    const dlg = $("#card-dlg"), cands = $(".cands", dlg);
    const cardReview = reviewBox($(".review-box", dlg));
    let cur = null, working = false;
    const adjust = moveZoom($("#adjust"), (A) => change({ crop: { x: A.x, y: A.y, zoom: A.zoom } }));
    const ai = deckAI(dlg, base, () => V, (nv) => { V = nv; }, (cid) => { refreshTile(cid); showCard(); });

    async function change(body, method = "PUT", url = null) {
      if (working) return;
      working = true;
      dlg.classList.add("busy");
      try {
        V = (await api(method, url || `${base}/cards/${cur}`, body)).data;
        refreshTile(cur);
        showCard();
        ai.show(cur);
      } catch (err) {
        toast(err.message, "error");
      } finally {
        working = false;
        dlg.classList.remove("busy");
      }
    }

    function showCard() {
      const back = cur === "BACK", f = back ? null : find(cur);
      $(".cd-title", dlg).textContent = back ? "Card back" : `${f.p.person_name} · card ${f.c.side.toUpperCase()}`;
      $("iframe", dlg).src = bust(back ? V.back_url : f.c.preview_url);
      $(".cd-back", dlg).hidden = !back;
      $(".cd-face", dlg).hidden = back;
      $(".cd-photos", dlg).hidden = !back && !f.c.photo;
      const now = back ? V.options.back_photo : f.c.asset;
      if (cardReview) cardReview.show(`deck:${V.id}:${cur}`, now || null);
      $$("button", cands).forEach((b) => b.classList.toggle("current", b.dataset.id === now));
      if (back) return;
      const then = V.options.pair_kind === "then-now";
      $(".cd-note", dlg).textContent = !f.c.photo ? "The name card for this pair."
        : then ? (f.c.side === "a" ? "Then: the earliest photos come first." : "Now: the latest photos come first.") : "";
      const pin = $("[data-pin]", dlg);
      pin.classList.toggle("on", f.p.pinned);
      $("span", pin).textContent = f.p.pinned ? "Pinned" : "Pin pair";
      pin.title = f.p.pinned ? "Unpin: let the photos change when the deck is updated" : "Keep these photos when the deck is updated";
      $("[data-adjust]", dlg).disabled = $("[data-cycle]", dlg).disabled = !f.c.photo;
    }

    async function loadPhotos(personId) {
      cands.innerHTML = "<li class='muted'>Loading photos from Immich…</li>";
      const tabs = $(".tabs", dlg);
      tabs.innerHTML = "";
      let data;
      try {
        const q = personId ? `?person_id=${encodeURIComponent(personId)}` : "";
        data = (await api("GET", `${base}/cards/${cur}/candidates${q}`)).data;
      } catch (err) {
        cands.innerHTML = "";
        return toast(err.message, "error");
      }
      const names = Object.fromEntries(V.pairs.map((p) => [p.person, p.person_name]));
      $(".cd-who", dlg).textContent = names[data.person_id] || "…";
      if (cur === "BACK") {
        [...new Set(V.pairs.map((p) => p.person))].forEach((id) => {
          const b = document.createElement("button");
          b.type = "button";
          b.className = "chip" + (id === data.person_id ? " on" : "");
          b.textContent = names[id];
          b.onclick = () => loadPhotos(id);
          tabs.append(b);
        });
      }
      cands.innerHTML = data.candidates.length ? "" : "<li class='muted'>No photos found.</li>";
      data.candidates.forEach((c) => {
        const li = document.createElement("li");
        const b = document.createElement("button");
        b.type = "button";
        b.className = c.current ? "current" : "";
        b.dataset.id = c.id;
        b.title = (c.year ? `${c.year}. ` : "") + (c.used_on ? `Already on a card of ${c.used_on}` : c.current ? "On this card now" : "Use this photo");
        b.innerHTML = `<img src="${c.thumb_url}" alt="" loading="lazy">${c.favourite ? "<span>★</span>" : ""}` +
          (c.used_on ? `<em>${c.used_on}</em>` : c.year ? `<em>${c.year}</em>` : "");
        b.onclick = async () => {
          await change(cur === "BACK" ? { asset: c.id } : { asset: c.id, year: c.year });
          if (cur === "BACK") {
            const o = $("option[value=photo]", opts.back_style);
            o.disabled = !V.options.back_photo;
            opts.back_style.value = V.options.back_style;
          }
        };
        li.append(b);
        cands.append(li);
      });
    }

    function openCard(cid) {
      cur = cid;
      showCard();
      ai.show(cid);
      const f = cid === "BACK" ? null : find(cid);
      if (!f || f.c.photo) loadPhotos(f ? null : (V.pairs[0] || {}).person);
      if (!dlg.open) dlg.showModal();
    }

    $("[data-cycle]", dlg).addEventListener("click", () => change(undefined, "POST", `${base}/cards/${cur}/cycle`));
    $("[data-pin]", dlg).addEventListener("click", () => change({ pinned: !find(cur).p.pinned }));
    $("[data-pattern]", dlg).addEventListener("click", async () => {
      await change({ back_style: "pattern" }, "PUT", `${base}/options`);
      opts.back_style.value = "pattern";
    });
    $("[data-adjust]", dlg).addEventListener("click", () => {
      const f = find(cur);
      adjust.open({ id: f.c.asset, label: f.p.person_name, ratio: V.options.size === "square" ? 1 : 63.5 / 88.9,
                    crop: f.c.crop || { x: 50, y: 35, zoom: 1 }, reset: { x: 50, y: 35, zoom: 1 } });
    });
    $("[data-add-pair]", dlg).addEventListener("click", (e) => busy(e.currentTarget, async () => {
      await api("POST", `${base}/cards`, { person: find(cur).p.person });
      location.reload();
    }));
    $("[data-delete-pair]", dlg).addEventListener("click", (e) => {
      if (!window.confirm(`Remove this pair of ${find(cur).p.person_name}?`)) return;
      busy(e.currentTarget, async () => { await api("DELETE", `${base}/cards/${cur}`); location.reload(); });
    });
    void common;
  };

  /* ---------------------------------------------------------------- Trump Cards */
  Pages.trumps = function (V) {
    const base = `/api/decks/${V.id}`;
    const bust = (url) => `${url}?t=${Date.now()}`;
    const saved = (msg) => toast(msg || "Saved. Update the deck to use it.");
    const card = (cid) => V.cards.find((c) => c.id === cid);
    const esc = (t) => String(t == null ? "" : t).replace(/[&<>"']/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch]));
    const pct = (x) => Math.round((x || 0) * 100);
    const common = deckCommon(() => V, base, saved);

    /* ---- the card grid ---- */
    function refreshTiles(old) {
      const before = Object.fromEntries((old || []).map((c) => [c.id, JSON.stringify(c)]));
      V.cards.forEach((c) => {
        const t = $(`.ttile[data-cid="${c.id}"]`);
        if (!t) return;
        if (before[c.id] !== JSON.stringify(c)) $("iframe", t).src = bust(c.preview_url);
        t.classList.toggle("pinned", c.pinned);
        $(".who", t).textContent = `${c.code} · ${c.title}`;
        const m = $(".meter", t);
        m.title = `Wins about ${pct(c.strength)}% of rounds`;
        $("i", m).style.width = `${pct(c.strength)}%`;
      });
    }
    $$(".ttile.ctile").forEach((t) => t.addEventListener("click", () => openCard(t.dataset.cid)));
    async function update(method, url, body, msg) {
      const old = V.cards;
      V = (await api(method, url, body)).data;
      refreshTiles(old);
      renderStats();
      if (msg) toast(msg);
    }

    /* ---- categories ---- */
    let cats = V.categories.map((c) => ({ ...c }));
    const catForm = $("#cats"), catBody = $("tbody", catForm), pick = $("#cat-pick");
    const lib = Object.fromEntries(Object.values(V.packs).flatMap((p) => p.categories).map((c) => [c.key, c]));
    function renderCats() {
      catBody.innerHTML = cats.map((c, i) => `<tr data-i="${i}">
        <td data-l="Name"><input name="name" value="${esc(c.name)}" maxlength="28" required aria-label="Name"></td>
        <td data-l="What it means">${c.real ? `<span class="muted small">Real data from Immich</span>` : `<input name="meaning" value="${esc(c.meaning)}" maxlength="90" aria-label="What it means">`}</td>
        <td data-l="Wins"><select name="higher" aria-label="Which wins" ${c.real ? "disabled" : ""}>
          <option value="1" ${c.higher ? "selected" : ""}>▲ High</option>
          <option value="0" ${c.higher ? "" : "selected"}>▼ Low</option></select></td>
        <td data-l="From"><input name="lo" type="number" step="any" value="${c.lo}" aria-label="From" ${c.real ? "disabled" : ""}></td>
        <td data-l="To"><input name="hi" type="number" step="any" value="${c.hi}" aria-label="To" ${c.real ? "disabled" : ""}></td>
        <td data-l="Unit"><input name="unit" value="${esc(c.unit)}" maxlength="12" aria-label="Unit"></td>
        <td><button type="button" class="mini" data-remove title="Remove">✕</button></td></tr>`).join("");
      const [lo, hi] = V.limits.categories;
      $("#cat-count").textContent = `${cats.length} chosen (${lo} to ${hi})`;
    }
    function readCats() {
      $$("tr", catBody).forEach((tr) => {
        const c = cats[parseInt(tr.dataset.i, 10)], f = (n) => $(`[name=${n}]`, tr);
        c.name = f("name").value.trim();
        c.unit = f("unit").value.trim();
        if (c.real) return;
        c.meaning = f("meaning").value.trim();
        c.higher = f("higher").value === "1";
        c.lo = parseFloat(f("lo").value);
        c.hi = parseFloat(f("hi").value);
      });
    }
    catBody.addEventListener("click", (e) => {
      const b = e.target.closest("[data-remove]");
      if (!b) return;
      readCats();
      cats.splice(parseInt(b.closest("tr").dataset.i, 10), 1);
      renderCats();
    });
    pick.addEventListener("change", () => {
      const key = pick.value;
      pick.value = "";
      if (!key) return;
      readCats();
      if (cats.length >= V.limits.categories[1]) return toast(`A deck can have at most ${V.limits.categories[1]} categories.`, "error");
      if (key === "_own") {
        cats.push({ key: `own-${Math.random().toString(36).slice(2, 8)}`, name: "New category", meaning: "",
                    higher: true, lo: 1, hi: 100, unit: "", real: null });
      } else if (cats.some((c) => c.key === key)) {
        return toast("That category is already in the deck.");
      } else cats.push({ ...lib[key] });
      renderCats();
      const last = $("tr:last-child [name=name]", catBody);
      if (last) last.focus();
    });
    $$("[data-pack]").forEach((b) => b.addEventListener("click", () => {
      const pack = V.packs[b.dataset.pack];
      if (!window.confirm(`Use the first ${V.limits.categories[1]} categories of "${pack.label}"? You can swap them afterwards.`)) return;
      cats = pack.categories.slice(0, V.limits.categories[1]).map((c) => ({ ...c }));
      renderCats();
    }));
    catForm.addEventListener("submit", (e) => {
      e.preventDefault();
      readCats();
      busy($("button.primary", catForm), async () => {
        await api("PUT", `${base}/categories`, { categories: cats });
        location.reload();
      });
    });
    renderCats();

    /* ---- stats table ---- */
    const stats = $("#stats");
    function renderStats() {
      if (!stats) return;
      $("tbody", stats).innerHTML = V.cards.map((c) => `<tr data-cid="${c.id}">
        <th><b>${esc(c.code)}</b> ${esc(c.title)}${c.super ? " <small class='super-tag'>SUPER</small>" : ""}</th>
        ${V.categories.map((k) => {
          const v = c.stats[k.key], locked = c.locked.includes(k.key), good = c.good_at.includes(k.key);
          if (k.real || c.super) return `<td class="ro">${esc(c.shown[k.key])}</td>`;
          return `<td class="${locked ? "locked" : ""}${good ? " good" : ""}"><input type="number" step="any" min="${k.lo}" max="${k.hi}"
            data-key="${k.key}" value="${v == null ? "" : v}" aria-label="${esc(c.title)}: ${esc(k.name)}"
            title="${locked ? "Fixed by you. Clear to let the app choose." : good ? "Good at this" : "Chosen by the app"}"></td>`;
        }).join("")}
        <td><span class="meter" title="Wins about ${pct(c.strength)}% of rounds"><i style="width:${pct(c.strength)}%"></i></span></td></tr>`).join("");
    }
    if (stats) {
      stats.addEventListener("change", async (e) => {
        const inp = e.target.closest("input[data-key]");
        if (!inp) return;
        const cid = inp.closest("tr").dataset.cid, raw = inp.value.trim();
        try {
          await update("PUT", `${base}/cards/${cid}`, { stats: { [inp.dataset.key]: raw === "" ? null : parseFloat(raw) } });
        } catch (err) { toast(err.message, "error"); renderStats(); }
      });
      $("#rebalance").addEventListener("click", (e) => busy(e.currentTarget, () =>
        update("POST", `${base}/rebalance`, {}, "Rebalanced. Values you typed stayed put.")));
      renderStats();
    }

    /* ---- options ---- */
    const opts = $("#options");
    opts.addEventListener("submit", (e) => {
      e.preventDefault();
      busy($("button", opts), async () => {
        await api("PUT", `${base}/options`, {
          colour: opts.colour.value, title_card: opts.title_card.checked, rules_card: opts.rules_card.checked,
          codes: opts.codes.checked, back_style: opts.back_style.value, back_colour: opts.back_colour.value,
          back_title: opts.back_title.value.trim(),
        });
        location.reload();
      });
    });

    /* ---- one card ---- */
    const dlg = $("#card-dlg"), form = $(".cd-text", dlg), sel = $(".cd-person", dlg), cands = $(".cands", dlg);
    const cardReview = reviewBox($(".review-box", dlg));
    const names = Object.fromEntries($$("option", sel).map((o) => [o.value, o.textContent]));
    let cur = null, working = false;
    const adjust = moveZoom($("#adjust"), (A) => change({ crop: { x: A.x, y: A.y, zoom: A.zoom } }));
    const refreshOne = (cid) => {
      const t = $(`.ttile[data-cid="${cid}"]`);
      if (t) $("iframe", t).src = bust(cid === "BACK" ? V.back_url : card(cid).preview_url);
      showCard(false);
    };
    const ai = deckAI(dlg, base, () => V, (nv) => { V = nv; }, refreshOne);

    async function change(body, method = "PUT", url = null) {
      if (working) return;
      working = true;
      dlg.classList.add("busy");
      try {
        await update(method, url || `${base}/cards/${cur}`, body);
        if (cur === "BACK") $("iframe", $('.ttile[data-cid="BACK"]')).src = bust(V.back_url);
        showCard(false);
        ai.show(cur);
      } catch (err) {
        toast(err.message, "error");
      } finally {
        working = false;
        dlg.classList.remove("busy");
      }
    }

    function showCard(fill = true) {
      const back = cur === "BACK", c = back ? null : card(cur);
      $(".cd-title", dlg).textContent = back ? "Card back" : `${c.code} · ${c.title}`;
      $("iframe", dlg).src = bust(back ? V.back_url : c.preview_url);
      $(".cd-back", dlg).hidden = !back;
      form.hidden = back;
      const now = back ? V.options.back_photo : c.asset;
      if (cardReview) cardReview.show(`deck:${V.id}:${cur}`, now || null);
      $$("button", cands).forEach((b) => b.classList.toggle("current", b.dataset.id === now));
      if (back) return;
      if (fill) {
        form.elements.title.value = c.title;
        form.fact.value = c.fact;
        form.super.checked = c.super;
        $(".chips", form).innerHTML = V.categories.filter((k) => !k.real).map((k) =>
          `<label class="chip check"><input type="checkbox" value="${k.key}" ${c.good_at.includes(k.key) ? "checked" : ""}> ${esc(k.name)}</label>`).join("");
        form.kryptonite.innerHTML = `<option value="">None</option>` + V.cards.filter((x) => x.id !== c.id)
          .map((x) => `<option value="${x.id}" ${V.kryptonite === x.id ? "selected" : ""}>${esc(x.code)} ${esc(x.title)}</option>`).join("");
      }
      sel.value = c.person;
      $(".kryptonite", form).hidden = !form.super.checked;
      const pin = $("[data-pin]", dlg);
      pin.classList.toggle("on", c.pinned);
      $("span", pin).textContent = c.pinned ? "Pinned" : "Pin";
      pin.title = c.pinned ? "Unpin: let the photo change when the deck is updated" : "Keep this photo when the deck is updated";
      $("[data-adjust]", dlg).disabled = $("[data-cycle]", dlg).disabled = !c.asset;
    }

    async function loadPhotos(personId) {
      cands.innerHTML = "<li class='muted'>Loading photos from Immich…</li>";
      const tabs = $(".tabs", dlg);
      tabs.innerHTML = "";
      let data;
      try {
        const q = personId ? `?person_id=${encodeURIComponent(personId)}` : "";
        data = (await api("GET", `${base}/cards/${cur}/candidates${q}`)).data;
      } catch (err) {
        cands.innerHTML = "";
        return toast(err.message, "error");
      }
      $(".cd-who", dlg).textContent = names[data.person_id] || "…";
      if (cur === "BACK") {
        [...new Set([...common.people(), ...V.cards.map((c) => c.person)])].filter((id) => names[id]).forEach((id) => {
          const b = document.createElement("button");
          b.type = "button";
          b.className = "chip" + (id === data.person_id ? " on" : "");
          b.textContent = names[id];
          b.onclick = () => loadPhotos(id);
          tabs.append(b);
        });
      }
      cands.innerHTML = data.candidates.length ? "" : "<li class='muted'>No photos found.</li>";
      data.candidates.forEach((c) => {
        const li = document.createElement("li"), b = document.createElement("button");
        b.type = "button";
        b.className = c.current ? "current" : "";
        b.dataset.id = c.id;
        b.title = c.used_on ? `Already on ${c.used_on}` : c.current ? "On this card now" : "Use this photo";
        b.innerHTML = `<img src="${c.thumb_url}" alt="" loading="lazy">${c.favourite ? "<span>★</span>" : ""}` +
          (c.used_on ? `<em>${esc(c.used_on)}</em>` : "");
        b.onclick = async () => {
          await change({ asset: c.id });
          if (cur === "BACK") {
            const o = $("option[value=photo]", opts.back_style);
            o.disabled = !V.options.back_photo;
            opts.back_style.value = V.options.back_style;
          }
        };
        li.append(b);
        cands.append(li);
      });
    }

    function openCard(cid) {
      cur = cid;
      showCard();
      loadPhotos(cid === "BACK" ? null : card(cid).person);
      ai.show(cid);
      if (!dlg.open) dlg.showModal();
    }

    form.super.addEventListener("change", () => { $(".kryptonite", form).hidden = !form.super.checked; });
    $(".chips", form).addEventListener("change", (e) => {
      if ($$("input:checked", form.querySelector(".chips")).length > 2) {
        e.target.checked = false;
        toast("Choose at most two.");
      }
    });
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      const c = card(cur);
      const good = $$(".chips input:checked", form).map((x) => x.value);
      await change({ title: form.elements.title.value.trim(), fact: form.fact.value.trim(), good_at: good, super: form.super.checked });
      const k = form.super.checked ? form.kryptonite.value || null : V.kryptonite === c.id ? null : V.kryptonite;
      if (form.super.checked && k !== V.kryptonite) await change({ card: k }, "PUT", `${base}/kryptonite`);
      showCard();
      toast("Saved.");
    });
    sel.addEventListener("change", async () => {
      await change({ person: sel.value });
      loadPhotos(sel.value);
    });
    $("[data-cycle]", dlg).addEventListener("click", () => change(undefined, "POST", `${base}/cards/${cur}/cycle`));
    $("[data-pin]", dlg).addEventListener("click", () => change({ pinned: !card(cur).pinned }));
    $("[data-pattern]", dlg).addEventListener("click", async () => {
      await change({ back_style: "pattern" }, "PUT", `${base}/options`);
      opts.back_style.value = "pattern";
    });
    $("[data-add-card]", dlg).addEventListener("click", (e) => busy(e.currentTarget, async () => {
      await api("POST", `${base}/cards`, { person: card(cur).person });
      location.reload();
    }));
    $("[data-delete-card]", dlg).addEventListener("click", (e) => {
      if (!window.confirm(`Remove ${card(cur).title}'s card from the deck?`)) return;
      busy(e.currentTarget, async () => { await api("DELETE", `${base}/cards/${cur}`); location.reload(); });
    });
    $("[data-adjust]", dlg).addEventListener("click", () => {
      const c = card(cur);
      const doc = $("iframe", dlg).contentDocument, art = doc && doc.querySelector(".art");
      let ratio = 58.8 / 43;
      if (art) {
        const r = art.getBoundingClientRect();
        if (r.width && r.height) ratio = r.width / r.height;
      }
      adjust.open({ id: c.asset, label: c.title, ratio, crop: c.crop || { x: 50, y: 35, zoom: 1 },
                    reset: { x: 50, y: 35, zoom: 1 } });
    });
  };

  /* ---------------------------------------------------------------- birthdays */
  Pages.birthdays = function () {
    const esc = (t) => String(t ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
    const save = async (items, msg) => {
      const { data } = await api("PUT", "/api/birthdays", { items });
      const im = data.immich;  // set when "Also save birthdays in <source>" is on
      let wait = 600;
      if (im && im.error) {
        toast(msg);
        toast(im.error, "error");
        wait = 6000;
      } else if (im && (im.written || im.no_year)) {
        const parts = [];
        const n = (k, one) => (k === 1 ? `1 ${one}` : `${k} ${one}s`);
        if (im.written) parts.push(`${n(im.written, "date")} also saved in ${im.label}`);
        if (im.no_year) parts.push(`${n(im.no_year, "date")} without a year kept in Paper Folk only`);
        toast(`${msg}. ${parts.join("; ")}.`);
        wait = 2500;
      } else {
        toast(msg);
      }
      setTimeout(() => location.reload(), wait);
    };

    /* Set one birthday by hand */
    const dlg = $("#set-date"), f = $("form", dlg);
    let who = null;
    $$("[data-edit]").forEach((b) => b.addEventListener("click", () => {
      who = b.closest("tr");
      $("[data-who]", dlg).textContent = who.dataset.name;
      const d = who.dataset.date;
      const m = d.match(/^(\d{4}|-)-?(\d{2})-(\d{2})$/);
      f.year.value = m && m[1] !== "-" ? m[1] : "";
      f.month.value = m ? String(Number(m[2])) : "1";
      f.day.value = m ? String(Number(m[3])) : "";
      dlg.showModal();
      f.day.focus();
    }));
    dlg.addEventListener("close", () => {
      if (dlg.returnValue !== "save" || !who) return;
      const pad = (n) => String(n).padStart(2, "0");
      const md = `${pad(f.month.value)}-${pad(f.day.value)}`;
      const date = f.year.value ? `${f.year.value}-${md}` : `--${md}`;
      save([{ person: who.dataset.id, date, from: "manual" }], `Saved ${who.dataset.name}'s birthday`)
        .catch((e) => toast(e.message, "error"));
    });
    $$("[data-reset]").forEach((b) => b.addEventListener("click", () => busy(b, () => {
      const tr = b.closest("tr");
      return save([{ person: tr.dataset.id, date: null }], tr.dataset.sourceDate
        ? `${tr.dataset.name} uses the date from your photos again` : `Removed ${tr.dataset.name}'s birthday`);
    })));

    /* Copy the birthdays kept here to the photo source, after a confirmation in the page */
    const copyStart = $("#copy-start");
    if (copyStart) {
      const ask = $("#copy-ask"), confirmBox = $("#copy-confirm");
      copyStart.addEventListener("click", () => { ask.hidden = true; confirmBox.hidden = false; });
      $("#copy-cancel").addEventListener("click", () => { confirmBox.hidden = true; ask.hidden = false; });
      const go = $("#copy-go");
      go.addEventListener("click", () => busy(go, async () => {
        const { data } = await api("POST", "/api/birthdays/copy", {});
        const n = (k, one) => (k === 1 ? `1 ${one}` : `${k} ${one}s`);
        if (data.error) {
          if (data.written) toast(`${n(data.written, "birthday")} copied to ${data.label}`);
          toast(data.error, "error");
          setTimeout(() => location.reload(), 6000);
        } else {
          toast(`${n(data.written, "birthday")} copied to ${data.label}`);
          setTimeout(() => location.reload(), 1500);
        }
      }));
    }

    /* Import from a contacts file */
    const input = $("#contacts-file"), review = $("#review"), body = $("#review-table tbody");
    let file = "", contacts = [];  // only in this page, never stored
    input.addEventListener("change", async () => {
      const fl = input.files[0];
      if (!fl) return;
      if (fl.size > 5 * 1024 * 1024) { toast("That file is too big (5 MB at most)", "error"); return; }
      try {
        const text = await fl.text();
        const { data } = await api("POST", "/api/birthdays/read", { filename: fl.name, text });
        showReview(data);
      } catch (e) { toast(e.message, "error"); input.value = ""; }
    });
    function showReview(data) {
      file = data.file;
      contacts = data.choices;
      const found = data.rows.filter((r) => r.match).length;
      $("#review-summary").textContent = `${data.contacts} contacts with a birthday in ${file}. ` +
        `${found} of ${data.rows.length} people matched. Tick the birthdays to save; sure matches for people without a birthday are ticked already.`;
      const opts = (sel) => `<option value="">No birthday</option>` + data.choices.map((c, i) =>
        `<option value="${i}"${sel === i ? " selected" : ""}>${esc(c.name)}: ${esc(c.shown)}</option>`).join("");
      body.innerHTML = data.rows.map((r) => {
        const sel = r.match ? data.choices.findIndex((c) => c.name === r.contact && c.date === r.date) : -1;
        const label = r.same ? "Already set" : r.match === "sure" ? "Same name" : r.match === "likely" ? "Check: similar name" : "No match";
        const others = r.others.length ? `<br><small class="muted">The contacts also have ${esc(r.others.join(", "))}</small>` : "";
        return `<tr data-id="${esc(r.id)}" class="${r.match || "none"}${r.same ? " same" : ""}">
          <td><input type="checkbox" aria-label="Save ${esc(r.name)}'s birthday" ${r.tick && !r.same ? "checked" : ""} ${r.same ? "disabled" : ""}></td>
          <td><span class="who"><img src="${esc(r.face_url)}" alt="" loading="lazy">${esc(r.name)}</span></td>
          <td>${esc(r.current_shown || "—")}</td>
          <td><select aria-label="Contact for ${esc(r.name)}">${opts(sel)}</select>${others}</td>
          <td class="muted">${label}</td></tr>`;
      }).join("");
      $$("tr", body).forEach((tr) => {
        const box = $("input", tr), sel = $("select", tr);
        sel.addEventListener("change", () => { box.disabled = false; box.checked = sel.value !== ""; });
        box.addEventListener("change", () => { if (box.checked && sel.value === "") box.checked = false; });
      });
      review.hidden = false;
      review.scrollIntoView({ behavior: "smooth", block: "start" });
    }

    /* A contacts server or birthday calendar, kept in Settings */
    const srcForm = (id, key, fields) => {
      const fm = $(id);
      if (!fm) return;
      fm.addEventListener("submit", (e) => {
        e.preventDefault();
        busy($("button[type=submit]", fm), async () => {
          const body = {};
          body[key] = fields(fm);
          await api("PUT", "/api/birthday-sources", body);
          toast("Saved");
          setTimeout(() => location.reload(), 500);
        });
      });
      const clear = $("[data-clear]", fm);
      if (clear) clear.addEventListener("click", () => busy(clear, async () => {
        const body = {};
        body[key] = { clear: true };
        await api("PUT", "/api/birthday-sources", body);
        location.reload();
      }));
      const check = $("[data-check]", fm);
      if (check) check.addEventListener("click", () => busy(check, async () => {
        const { data } = await api("POST", "/api/birthdays/check", { source: check.dataset.check });
        showReview(data);
      }));
    };
    srcForm("#carddav", "carddav", (fm) => ({ url: fm.url.value.trim(), user: fm.user.value.trim(),
      password: fm.password.value, insecure: fm.insecure.checked }));
    srcForm("#ics", "ics", (fm) => ({ url: fm.url.value.trim() }));
    $("#review-cancel").addEventListener("click", () => { review.hidden = true; body.innerHTML = ""; input.value = ""; contacts = []; });
    $("#review-save").addEventListener("click", (e) => busy(e.currentTarget, async () => {
      const choices = [];
      $$("tr", body).forEach((tr) => {
        const box = $("input", tr), sel = $("select", tr);
        if (box.checked && sel.value !== "") choices.push({ person: tr.dataset.id, idx: Number(sel.value) });
      });
      if (!choices.length) { toast("Nothing ticked", "error"); return; }
      await save(choices.map((c) => ({ person: c.person, date: contacts[c.idx].date, from: file })),
        `Saved ${choices.length} birthday${choices.length === 1 ? "" : "s"}`);
    }));
  };

  /* ---------------------------------------------------------------- home */
  Pages.home = function () {
    const yf = $("#new-years");
    $("[data-new-years]").addEventListener("click", (e) => {
      e.preventDefault();
      yf.hidden = false;
      yf.person.focus();
    });
    yf.person.addEventListener("change", () => {
      const o = yf.person.selectedOptions[0];
      if (o && o.value && !yf.name.value) yf.name.value = `${o.textContent.replace(/ \(born.*$/, "")} through the years`;
    });
    yf.addEventListener("submit", (e) => {
      e.preventDefault();
      busy($("button", yf), async () => {
        const { data } = await api("POST", "/api/years", { name: yf.name.value.trim(), person: yf.person.value });
        location.href = `/years/${data.id}`;
      });
    });
    const bf = $("#new-bday");
    const newCard = (person, btn) => busy(btn, async () => {
      const { data } = await api("POST", "/api/bday", { person });
      location.href = `/bday/${data.id}`;
    });
    $("[data-new-bday]").addEventListener("click", (e) => {
      e.preventDefault();
      bf.hidden = false;
      bf.person.focus();
    });
    bf.addEventListener("submit", (e) => { e.preventDefault(); newCard(bf.person.value, $("button", bf)); });
    $$("[data-card-for]").forEach((b) => b.addEventListener("click", () => newCard(b.dataset.cardFor, b)));
    const form = $("#new-perpetual");
    $("[data-new-perpetual]").addEventListener("click", (e) => {
      e.preventDefault();
      form.hidden = false;
      form.name.focus();
    });
    form.addEventListener("submit", (e) => {
      e.preventDefault();
      busy($("button", form), async () => {
        const { data } = await api("POST", "/api/perpetual", { name: form.name.value.trim() });
        location.href = `/perpetual/${data.id}`;
      });
    });
  };

  /* ---------------------------------------------------------------- perpetual calendar */
  Pages.perpetual = function (V) {
    const base = `/api/perpetual/${V.id}`;
    const list = $("#perp-people");
    let excluded = V.excluded.slice();
    const count = () => {
      const shown = $$(".person", list).filter((li) => !li.hidden);
      const on = shown.filter((li) => !excluded.includes(li.dataset.id)).length;
      $("#people-count").textContent = `${on} of ${shown.length}`;
    };
    const showGroup = () => {
      const g = $("#group").value;
      $$(".person", list).forEach((li) => { li.hidden = !!g && !li.dataset.groups.split(" ").includes(g); });
      count();
    };
    const save = async (body, msg) => {
      try {
        V = (await api("PUT", base, body)).data;
        toast(msg || (V.generated_at ? "Saved. Update the calendar to use it." : "Saved."));
      } catch (err) { toast(err.message, "error"); }
    };
    list.addEventListener("change", (e) => {
      const id = e.target.value, li = e.target.closest(".person");
      excluded = e.target.checked ? excluded.filter((x) => x !== id) : [...excluded, id];
      li.classList.toggle("off", !e.target.checked);
      count();
      save({ excluded });
    });
    $("#group").addEventListener("change", (e) => { showGroup(); save({ group: e.target.value || null }); });
    showGroup();

    const opts = $("#options");
    opts.addEventListener("submit", (e) => {
      e.preventDefault();
      busy($("button", opts), async () => {
        await api("PUT", base, { show_years: opts.show_years.checked, cover: opts.cover.checked });
        location.reload();
      });
    });

    const box = $("#progress");
    const run = (btn, fresh) => busy(btn, async () => {
      btn.textContent = "Working…";
      const { data } = await api("POST", `${base}/generate`, { fresh });
      await follow(data, box);
      location.reload();
    });
    $("#generate").addEventListener("click", (e) => run(e.currentTarget, false));
    const fresh = $("#fresh");
    if (fresh) fresh.addEventListener("click", (e) => {
      if (window.confirm("New photos for every month? Pinned photos stay.")) run(e.currentTarget, true);
    });
    if (V.job && V.job.kind === "perpetual") busy($("#generate"), async () => { await follow(V.job, box); location.reload(); });

    $$("[data-shuffle]").forEach((b) => b.addEventListener("click", () => busy(b, async () => {
      await api("POST", `${base}/months/${b.dataset.shuffle}/shuffle`);
      location.reload();
    })));
    $$("[data-pin]").forEach((b) => b.addEventListener("click", () => busy(b, async () => {
      const m = b.closest("[data-month]").dataset.month, on = !b.classList.contains("on");
      await api("PUT", `${base}/months/${m}/pin`, { asset: b.dataset.pin, pinned: on });
      b.classList.toggle("on", on);
      b.closest("li").classList.toggle("pinned", on);
      b.title = on ? "Unpin" : "Keep this photo";
    })));
    $$("[data-export]").forEach((b) => b.addEventListener("click", () => busy(b, async () => {
      b.textContent = "Making PDF…";
      const { data } = await api("POST", `${base}/export`, { layout: b.dataset.export });
      const job = await follow(data, $("#ex-progress"));
      toast(`Saved ${job.result.files.join(" and ")}`);
      location.reload();
    })));
    if (V.job && V.job.kind === "perpetual-export")
      follow(V.job, $("#ex-progress")).then(() => location.reload()).catch((err) => toast(err.message, "error"));

    $("#rename").addEventListener("click", (e) => {
      const name = window.prompt("Rename", V.name);
      if (!name || name.trim() === V.name) return;
      busy(e.currentTarget, async () => { await api("PUT", base, { name: name.trim() }); location.reload(); });
    });
    $("#delete").addEventListener("click", (e) => {
      if (!window.confirm(`Delete "${V.name}"? Its exported PDFs stay in /output.`)) return;
      busy(e.currentTarget, async () => { await api("DELETE", base); location.href = "/"; });
    });
  };

  /* ---------------------------------------------------------------- Through the years */
  Pages.years = function (V) {
    const base = `/api/years/${V.id}`;
    const tile = (age) => V.tiles.find((t) => t.age === age);

    const opts = $("#options");
    opts.addEventListener("submit", (e) => {
      e.preventDefault();
      const to = opts.to_age.value.trim();
      busy($("button", opts), async () => {
        await api("PUT", base, {
          person: opts.person.value || null, title: opts.title.value.trim(), labels: opts.labels.value,
          missing: opts.missing.value, colour: opts.colour.value, paper: opts.paper.value,
          from_age: parseInt(opts.from_age.value, 10) || 0, to_age: to === "" ? null : parseInt(to, 10),
        });
        location.reload();
      });
    });

    const box = $("#progress");
    const run = (btn, fresh) => busy(btn, async () => {
      btn.textContent = "Working…";
      const { data } = await api("POST", `${base}/generate`, { fresh });
      const job = await follow(data, box);
      const miss = (job.result && job.result.missing) || [];
      if (miss.length) toast(`No photos found at age ${miss.join(", ")}.`);
      location.reload();
    });
    $("#generate").addEventListener("click", (e) => run(e.currentTarget, false));
    const fresh = $("#fresh");
    if (fresh) fresh.addEventListener("click", (e) => {
      if (window.confirm("Other photos for every year? Photos you chose or framed stay.")) run(e.currentTarget, true);
    });
    const faces = $("#faces");
    if (faces) faces.addEventListener("click", (e) => busy(e.currentTarget, async () => {
      const { data } = await api("POST", `${base}/faces`);
      const job = await follow(data, box);
      toast(`Framed ${job.result.framed} of ${job.result.photos} photos on the face. Photos you moved by hand stay as they are.`);
      location.reload();
    }));
    if (V.job && V.job.kind === "years") busy($("#generate"), async () => { await follow(V.job, box); location.reload(); });

    $$("[data-export]").forEach((b) => b.addEventListener("click", () => busy(b, async () => {
      const paper = b.dataset.paper || $("#poster-paper").value;
      b.textContent = "Making PDF…";
      const { data } = await api("POST", `${base}/export`, { layout: b.dataset.export, paper });
      const job = await follow(data, $("#ex-progress"));
      toast(`Saved ${job.result.files.join(" and ")}`);
      location.reload();
    })));
    if (V.job && V.job.kind === "years-export")
      follow(V.job, $("#ex-progress")).then(() => location.reload()).catch((err) => toast(err.message, "error"));

    /* ---- one year ---- */
    const dlg = $("#tile-dlg"), cands = $(".cands", dlg);
    let cur = null, dirty = false;
    const adjust = moveZoom($("#adjust"), (A) => change({ crop: { x: A.x, y: A.y, zoom: A.zoom } }));
    dlg.addEventListener("close", () => { if (dirty) location.reload(); });

    async function change(body, method = "PUT", url = null) {
      try {
        V = (await api(method, url || `${base}/ages/${cur}`, body)).data;
        dirty = true;
        show();
      } catch (err) { toast(err.message, "error"); }
    }
    function show() {
      const t = tile(cur);
      $(".cd-title", dlg).textContent = `Age ${t.age} · ${t.year}–${t.year + 1}`;
      const pin = $("[data-pin]", dlg);
      pin.classList.toggle("on", t.pinned);
      $("span", pin).textContent = t.pinned ? "Pinned" : "Pin";
      $("[data-adjust]", dlg).disabled = $("[data-pin]", dlg).disabled = $("[data-clear]", dlg).disabled = !t.asset;
      $$("button", cands).forEach((b) => b.classList.toggle("current", b.dataset.id === t.asset));
    }
    async function load() {
      cands.innerHTML = "<li class='muted'>Loading photos from Immich…</li>";
      let data;
      try { data = (await api("GET", `${base}/ages/${cur}/candidates`)).data; } catch (err) {
        cands.innerHTML = "";
        return toast(err.message, "error");
      }
      cands.innerHTML = data.candidates.length ? "" : "<li class='muted'>No photos of them from that year.</li>";
      data.candidates.forEach((c) => {
        const li = document.createElement("li");
        const b = document.createElement("button");
        b.type = "button";
        b.dataset.id = c.id;
        b.title = c.used_on != null ? `Already used at age ${c.used_on}` : c.others ? "With other people" : "Use this photo";
        b.innerHTML = `<img src="${c.thumb_url}" alt="" loading="lazy">${c.favourite ? "<span>★</span>" : ""}` +
          (c.used_on != null ? `<em>age ${c.used_on}</em>` : "");
        b.onclick = () => change({ asset: c.id });
        li.append(b);
        cands.append(li);
      });
      show();
    }
    $$(".ytile").forEach((b) => b.addEventListener("click", () => {
      cur = parseInt(b.dataset.age, 10);
      show();
      load();
      dlg.showModal();
    }));
    $("[data-cycle]", dlg).addEventListener("click", () => change(undefined, "POST", `${base}/ages/${cur}/cycle`));
    $("[data-pin]", dlg).addEventListener("click", () => change({ pinned: !tile(cur).pinned }));
    $("[data-clear]", dlg).addEventListener("click", () => change({ asset: null }));
    $("[data-adjust]", dlg).addEventListener("click", () => {
      const t = tile(cur);
      adjust.open({ id: t.asset, label: `age ${t.age}`, ratio: 1, crop: t.crop || { x: 50, y: 35, zoom: 1 },
                    reset: { x: 50, y: 35, zoom: 1 } });
    });

    $("#rename").addEventListener("click", (e) => {
      const name = window.prompt("Rename", V.name);
      if (!name || name.trim() === V.name) return;
      busy(e.currentTarget, async () => { await api("PUT", base, { name: name.trim() }); location.reload(); });
    });
    $("#delete").addEventListener("click", (e) => {
      if (!window.confirm(`Delete "${V.name}"? Its exported PDFs stay in /output.`)) return;
      busy(e.currentTarget, async () => { await api("DELETE", base); location.href = "/"; });
    });
  };

  /* ---------------------------------------------------------------- birthday cards */
  Pages.bday = function (V) {
    const base = `/api/bday/${V.id}`;
    const opts = $("#options");
    opts.addEventListener("submit", (e) => {
      e.preventDefault();
      const body = {
        person: opts.person.value, design: opts.design.value, inside_photo: opts.inside_photo.checked,
        credit: opts.credit.checked, size: opts.size.value, colour: opts.colour.value,
        age: opts.age.value ? parseInt(opts.age.value, 10) : null,
      };
      if (opts.message.value !== V.message) body.message = opts.message.value;
      if (opts.copies) body.copies = parseInt(opts.copies.value, 10);
      if (opts.colour.value === V.colour && !V.options.colour) delete body.colour;
      busy($("button", opts), async () => { await api("PUT", base, body); location.reload(); });
    });

    const box = $("#progress");
    const run = (btn, fresh) => busy(btn, async () => {
      btn.textContent = "Working…";
      const { data } = await api("POST", `${base}/generate`, { fresh });
      await follow(data, box);
      location.reload();
    });
    $("#generate").addEventListener("click", (e) => run(e.currentTarget, false));
    const fresh = $("#fresh");
    if (fresh) fresh.addEventListener("click", (e) => run(e.currentTarget, true));
    if (V.job && V.job.kind === "bday") busy($("#generate"), async () => { await follow(V.job, box); location.reload(); });

    const exp = $("#export");
    if (exp) exp.addEventListener("click", () => busy(exp, async () => {
      exp.textContent = "Making PDF…";
      const ox = $("#offset_x"), oy = $("#offset_y");
      const { data } = await api("POST", `${base}/export`, {
        offset_x: ox ? parseFloat(ox.value) || 0 : 0, offset_y: oy ? parseFloat(oy.value) || 0 : 0 });
      const job = await follow(data, $("#ex-progress"));
      toast(`Saved ${job.result.files.join(" and ")}`);
      location.reload();
    }));

    /* ---- one photo ---- */
    const dlg = $("#tile-dlg"), cands = $(".cands", dlg), label = $("input[name=label]", dlg);
    let cur = null, dirty = false;
    const slot = () => (cur === "inside" ? V.inside || {} : V.slots[cur]);
    const adjust = moveZoom($("#adjust"), (A) => change({ crop: { x: A.x, y: A.y, zoom: A.zoom } }));
    dlg.addEventListener("close", () => { if (dirty) location.reload(); });
    const ai = deckAI(dlg, base, () => V, (nv) => { V = nv; }, () => { dirty = true; });
    async function change(body) {
      try {
        V = (await api("PUT", `${base}/slots/${cur}`, body)).data;
        dirty = true;
        ai.show(String(cur));
        $$("button", cands).forEach((b) => b.classList.toggle("current", b.dataset.id === slot().asset));
      } catch (err) { toast(err.message, "error"); }
    }
    label.addEventListener("change", () => change({ label: label.value }));
    $$("[data-slot]").forEach((b) => b.addEventListener("click", async () => {
      cur = b.dataset.slot === "inside" ? "inside" : parseInt(b.dataset.slot, 10);
      $(".cd-title", dlg).textContent = cur === "inside" ? "Inside photo" : `Photo ${cur + 1}`;
      label.closest("label").hidden = cur === "inside";
      label.value = cur === "inside" ? "" : slot().label || "";
      $("[data-adjust]", dlg).disabled = !slot().asset;
      ai.show(String(cur));
      dlg.showModal();
      cands.innerHTML = "<li class='muted'>Loading photos from Immich…</li>";
      let data;
      try { data = (await api("GET", `${base}/slots/${cur}/candidates`)).data; } catch (err) {
        cands.innerHTML = "";
        return toast(err.message, "error");
      }
      cands.innerHTML = data.candidates.length ? "" : "<li class='muted'>No photos found.</li>";
      data.candidates.forEach((c) => {
        const li = document.createElement("li");
        const btn = document.createElement("button");
        btn.type = "button";
        btn.dataset.id = c.id;
        btn.className = c.current ? "current" : "";
        const tag = c.age != null ? `age ${c.age}` : c.year || "";
        btn.innerHTML = `<img src="${c.thumb_url}" alt="" loading="lazy">${c.favourite ? "<span>★</span>" : ""}${tag ? `<em>${tag}</em>` : ""}`;
        btn.onclick = async () => {
          const body = { asset: c.id };
          if (cur !== "inside" && V.options.design !== "age" && V.options.design !== "photo")
            body.label = V.options.design === "strip" && c.age != null ? `Age ${c.age}` : c.year || "";
          await change(body);
          label.value = cur === "inside" ? "" : slot().label || "";
          $("[data-adjust]", dlg).disabled = false;
        };
        li.append(btn);
        cands.append(li);
      });
    }));
    $("[data-adjust]", dlg).addEventListener("click", () => {
      const s = slot();
      adjust.open({ id: s.asset, label: "", ratio: 1, crop: s.crop || { x: 50, y: 35, zoom: 1 }, reset: { x: 50, y: 35, zoom: 1 } });
    });

    $("#rename").addEventListener("click", (e) => {
      const name = window.prompt("Rename", V.name);
      if (!name || name.trim() === V.name) return;
      busy(e.currentTarget, async () => { await api("PUT", base, { name: name.trim() }); location.reload(); });
    });
    $("#delete").addEventListener("click", (e) => {
      if (!window.confirm(`Delete "${V.name}"? Its exported PDFs stay in /output.`)) return;
      busy(e.currentTarget, async () => { await api("DELETE", base); location.href = "/"; });
    });
  };

  /* ---------------------------------------------------------------- photos (uploads) */
  /* Public server: sign out and change password, on the Settings page. */
  function account() {
    const out = $("#sign-out"), pw = $("#password");
    $$("form[data-own]").forEach((f) => {
      const name = f.dataset.own, out = $(".result", f);
      const show = (t, ok) => { out.hidden = false; out.textContent = t; out.className = `result ${ok ? "ok" : "error"}`; };
      f.addEventListener("submit", (e) => {
        e.preventDefault();
        busy($("button.primary", f), async () => {
          const body = { model: f.model.value };
          if (f.api_key.value.trim()) body.api_key = f.api_key.value.trim();
          if (f.enabled) body.enabled = f.enabled.checked;
          await api("PUT", `/api/account/ai/${name}`, body);
          if (body.api_key) {
            const { data: r } = await api("POST", `/api/account/ai/${name}/test`);
            if (!r.ok) { show(`Saved, but the check failed: ${r.message}`, false); return; }
          }
          location.reload();
        });
      });
      const t = $("[data-test]", f), r = $("[data-remove]", f);
      if (t) t.addEventListener("click", () => busy(t, async () => {
        const { data: res } = await api("POST", `/api/account/ai/${name}/test`);
        show(res.message, res.ok);
      }));
      if (r) r.addEventListener("click", () => busy(r, async () => {
        if (!confirm("Remove your key from Paper Folk? To stop it working everywhere, delete it at the service too.")) return;
        await api("DELETE", `/api/account/ai/${name}`);
        location.reload();
      }));
    });
    const del = $("#delete-me");
    if (del) del.addEventListener("submit", (e) => {
      e.preventDefault();
      if (!confirm("Delete your account and everything in it? This can't be undone.")) return;
      busy($("button", del), async () => {
        await api("DELETE", "/api/account", { email: del.email.value.trim() });
        location.href = "/login";
      });
    });
    $$("[data-unlink]").forEach((b) => b.addEventListener("click", () => busy(b, async () => {
      await api("DELETE", `/api/account/links/${b.dataset.unlink}`);
      location.reload();
    })));
    if (out) out.addEventListener("click", () => busy(out, async () => {
      await api("POST", "/api/auth/logout");
      location.href = "/login";
    }));
    if (pw) pw.addEventListener("submit", (e) => {
      e.preventDefault();
      busy($("button", pw), async () => {
        const first = !pw.old;
        await api("PUT", "/api/account/password", { old: pw.old ? pw.old.value : null, new: pw.new.value });
        pw.reset();
        toast(first ? "Password set." : "Password changed.");
        if (first) location.reload();
      });
    });
  }

  /* Public server, admins: people, invites and what they may use. */
  Pages.admin = function (me) {
    const esc = (t) => String(t ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
    const gb = (mb) => (mb ? `${+(mb / 1024).toFixed(1)} GB` : "no limit");
    const used = (b) => (b < 1024 * 1024 ? "under 1 MB" : b < 1024 ** 3 ? `${Math.round(b / 1024 ** 2)} MB` : `${(b / 1024 ** 3).toFixed(1)} GB`);
    const box = $("#users"), inv = $("#invite"), link = $("#invite-link"), pol = $("#policy");
    let policy = {};
    const showLink = (who, url) => {
      link.hidden = false;
      $(".who", link).textContent = who;
      $(".days", link).textContent = policy.invite_days;
      $(".url", link).value = url;
      $(".url", link).select();
    };
    $("#copy-link").addEventListener("click", () => {
      navigator.clipboard.writeText($(".url", link).value).then(() => toast("Link copied."), () => toast("Select the link and copy it.", "error"));
    });
    async function load() {
      const { data } = await api("GET", "/api/admin/users");
      policy = data.policy;
      box.innerHTML = `<ul class="adm-users">${data.users.map((u) => `
        <li data-id="${esc(u.id)}" data-name="${esc(u.name)}" class="${u.disabled ? "off" : ""}">
          <div class="who"><b>${esc(u.name)}</b>${u.role === "admin" ? ' <span class="tag">admin</span>' : ""}${
            u.disabled ? ' <span class="tag">switched off</span>' : u.invited && !u.has_password ? ' <span class="tag warn">invited</span>' : ""}
            ${u.links.map((l) => ` <span class="tag">${l === "google" ? "Google" : "OIDC"}</span>`).join("")}
            <span class="muted small">${esc(u.email)}</span></div>
          <div class="muted small">${used(u.used)}${u.root || !u.quota_mb ? "" : ` of ${gb(u.quota_mb)}`} used<br>
            ${u.ai_used}${u.root || !u.ai_allowance ? "" : ` of ${u.ai_allowance}`} AI picture${(u.root || !u.ai_allowance) && u.ai_used === 1 ? "" : "s"} this month${u.ai_limit != null ? " (their own limit)" : ""}</div>
          ${u.id === me ? '<div class="muted small">You</div>' : `<div class="acts">
            <button class="btn mini" data-act="quota">Storage</button>
            <button class="btn mini" data-act="ai">AI pictures</button>
            <button class="btn mini" data-act="link">${u.has_password ? "Password link" : "New invite link"}</button>
            <button class="btn mini" data-act="${u.disabled ? "on" : "off"}">${u.disabled ? "Switch on" : "Switch off"}</button>
            <button class="btn mini danger" data-act="delete">Delete</button></div>`}
        </li>`).join("")}</ul>`;
      for (const [k, v] of Object.entries(policy)) {
        if (k === "default_quota_mb") pol.default_quota_gb.value = +(v / 1024).toFixed(1);
        else if (k === "space_quota_mb") $("#space-default").value = +(v / 1024).toFixed(1);
        else if (k === "ai_for_users" || k === "own_ai_keys") pol[k].checked = v;
        else if (k === "sources_for_users") $$('[name="sources_for_users"]', pol).forEach((c) => (c.checked = v.includes(c.value)));
        else if (k === "allowed_hosts") pol.allowed_hosts.value = v.join("\n");
        else if (pol[k]) pol[k].value = v;
      }
    }
    box.addEventListener("click", (e) => {
      const b = e.target.closest("[data-act]");
      if (!b) return;
      const li = b.closest("li"), id = li.dataset.id, name = li.dataset.name;
      busy(b, async () => {
        const act = b.dataset.act;
        if (act === "link") {
          const { data } = await api("POST", `/api/admin/users/${id}/invite`);
          await load();
          showLink(name, data.invite_url);
          return;
        }
        if (act === "ai") {
          const v = prompt(`AI pictures ${name} may make a month (0 for no limit; leave empty for everyone's ${policy.ai_monthly_limit || "no limit"}):`);
          if (v === null || (v.trim() !== "" && (isNaN(+v) || +v < 0))) return;
          await api("PUT", `/api/admin/users/${id}`, { ai_limit: v.trim() === "" ? -1 : Math.round(+v) });
        } else if (act === "quota") {
          const v = prompt(`Photo storage for ${name}, in GB (0 for no limit):`);
          if (v === null || v.trim() === "" || isNaN(+v)) return;
          await api("PUT", `/api/admin/users/${id}`, { quota_mb: Math.round(+v * 1024) });
        } else if (act === "delete") {
          if (!confirm(`Delete ${name}'s account, with their calendars, cards and photos? This can't be undone.`)) return;
          await api("DELETE", `/api/admin/users/${id}`);
          toast(`${name} deleted.`);
        } else {
          await api("PUT", `/api/admin/users/${id}`, { disabled: act === "off" });
        }
        await load();
      });
    });
    inv.addEventListener("submit", (e) => {
      e.preventDefault();
      busy($("button", inv), async () => {
        const q = inv.quota_gb.value.trim();
        const { data } = await api("POST", "/api/admin/users", {
          name: inv.name.value.trim(), email: inv.email.value.trim(), role: inv.admin.checked ? "admin" : "user",
          quota_mb: q === "" ? null : Math.round(+q * 1024),
        });
        inv.reset();
        await load();
        showLink(data.user.name, data.invite_url);
      });
    });
    pol.addEventListener("submit", (e) => {
      e.preventDefault();
      busy($("button", pol), async () => {
        const { data } = await api("PUT", "/api/admin/policy", {
          default_quota_mb: Math.round(+pol.default_quota_gb.value * 1024),
          space_quota_mb: Math.round(+$("#space-default").value * 1024),
          ai_for_users: pol.ai_for_users.checked,
          own_ai_keys: pol.own_ai_keys.checked,
          ai_monthly_limit: +pol.ai_monthly_limit.value,
          sources_for_users: $$('[name="sources_for_users"]:checked', pol).map((c) => c.value),
          allowed_hosts: pol.allowed_hosts.value.split(/[\s,]+/).filter(Boolean),
          session_days: +pol.session_days.value, invite_days: +pol.invite_days.value,
          support_url: pol.support_url.value.trim(),
        });
        policy = data;
        toast("Saved.");
      });
    });
    load().catch((e) => (box.innerHTML = `<p class="banner error">${esc(e.message)}</p>`));
    if ($("#sso-forms")) signInProviders(esc);
    adminSpacesEvents(esc, gb, used);
    adminSpaces(esc, gb, used).catch((e) => ($("#admin-spaces").innerHTML = `<p class="banner error">${esc(e.message)}</p>`));
  };

  /* People and limits, first admin: Google and OpenID Connect. */
  async function signInProviders(esc) {
    const box = $("#sso-forms");
    const { data } = await api("GET", "/api/admin/signin");
    box.innerHTML = data.providers.map((p) => `
      <form class="card inner" data-p="${p.name}" autocomplete="off">
        <h3>${p.name === "google" ? "Google" : "OpenID Connect"} ${p.ready ? '<span class="tag">on</span>' : ""}</h3>
        <p class="muted small">${p.name === "google"
          ? `In the <a href="${p.console}" target="_blank" rel="noopener">Google Cloud console</a>, create an <b>OAuth client ID</b> for a <b>Web application</b>, with this <b>authorised redirect URI</b>:`
          : "For Authentik, Authelia, Keycloak, Pocket ID, Microsoft and others. Create an app (client) there with this redirect URI:"}</p>
        <p class="uri">${esc(p.redirect_uri)}</p>
        ${p.from_env ? '<p class="muted small">Set by environment variables.</p>' : ""}
        ${p.name === "oidc" ? `
          <label>Button name <input name="label" value="${esc(p.label)}" maxlength="40" placeholder="e.g. Authentik"></label>
          <label>Issuer <small>The address its set-up is under: it has /.well-known/openid-configuration.</small>
            <input name="issuer" value="${esc(p.issuer)}" placeholder="https://auth.example.com/application/o/paper-folk/"></label>` : ""}
        <label>Client ID <input name="client_id" value="${esc(p.client_id)}" ${p.from_env ? "disabled" : ""}></label>
        <label>Client secret <input name="client_secret" type="password" placeholder="${p.has_secret ? esc(p.secret_masked) + " (saved)" : ""}" ${p.from_env ? "disabled" : ""}></label>
        ${p.name === "oidc" ? `<label class="check"><input type="checkbox" name="trust_email" ${p.trust_email ? "checked" : ""}> Trust its emails
          <small>Only if it checks everyone's email. Otherwise people link by opening their invite link.</small></label>` : ""}
        <label class="check"><input type="checkbox" name="enabled" ${p.enabled ? "checked" : ""}> Show the button</label>
        <div class="row"><button class="btn small primary">Save</button> <button type="button" class="btn small" data-check>Check</button></div>
        <p class="result" hidden></p>
      </form>`).join("");
    $$("form", box).forEach((f) => {
      const out = $(".result", f), show = (t, ok) => { out.hidden = false; out.textContent = t; out.className = `result ${ok ? "ok" : "error"}`; };
      f.addEventListener("submit", (e) => {
        e.preventDefault();
        busy($("button", f), async () => {
          const body = { enabled: f.enabled.checked };
          if (!f.client_id.disabled) body.client_id = f.client_id.value.trim();
          if (f.client_secret.value && !f.client_secret.disabled) body.client_secret = f.client_secret.value;
          if (f.issuer) body.issuer = f.issuer.value.trim();
          if (f.label) body.name = f.label.value.trim();
          if (f.trust_email) body.trust_email = f.trust_email.checked;
          const { data: p } = await api("PUT", `/api/admin/signin/${f.dataset.p}`, body);
          f.client_secret.value = "";
          show(p.ready ? "Saved. The button is on the sign-in page." : "Saved. Add the client ID and secret to switch it on.", true);
        });
      });
      $("[data-check]", f).addEventListener("click", (e) => busy(e.target, async () => {
        const { data: r } = await api("POST", `/api/admin/signin/${f.dataset.p}/check`);
        show(r.message, r.ok);
      }));
    });
  }

  Pages.photos = function (V) {
    const esc = (t) => String(t ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
    const byId = () => Object.fromEntries(V.people.map((p) => [p.id, p]));
    const nice = (d) => {
      if (!d) return "";
      const m = /^(\d{4}|-)-?(\d{2})-(\d{2})$/.exec(d);
      if (!m) return d;
      const month = new Date(2000, +m[2] - 1, 1).toLocaleString(undefined, { month: "short" });
      return `${+m[3]} ${month}${m[1] !== "-" ? " " + m[1] : ""}`;
    };
    let filter = "all";

    async function refresh() {
      V = (await api("GET", "/api/uploads")).data;
      render();
    }
    function render() {
      const meter = $("#storage .meter span");
      if (meter) meter.style.width = V.quota ? `${Math.min(100, (V.used / V.quota) * 100)}%` : "0";
      $("#storage-text").textContent = V.storage;
      $("#people").innerHTML = V.people.map((p) => `<li><button type="button" class="up-person${p.hidden ? " hidden-person" : ""}" data-person="${p.id}">
          <img src="${esc(p.face_url)}" alt="" loading="lazy">
          <span><b>${esc(p.name)}</b><small>${p.birthday ? esc(nice(p.birthday)) : "No birthday"} · ${p.photos} photo${p.photos === 1 ? "" : "s"}${p.hidden ? " · hidden" : ""}</small></span>
        </button></li>`).join("") || `<li class="muted">Nobody yet: add the first person below.</li>`;
      const unnamed = V.photos.filter((ph) => ph.unnamed).length;
      const mine = V.photos.filter((ph) => ph.mine).length;
      const chips = [["all", `All ${V.photos.length}`], ["unnamed", `Need names ${unnamed}`],
        ...(V.space && mine ? [["mine", `Added by me ${mine}`]] : []),
        ...V.people.filter((p) => p.photos).map((p) => [p.id, p.name])];
      if (!chips.some(([k]) => k === filter)) filter = "all";
      $("#filters").innerHTML = chips.map(([k, label]) =>
        `<button type="button" class="chip${k === filter ? " on" : ""}" data-filter="${esc(k)}">${esc(label)}</button>`).join("");
      const people = byId();
      const shown = V.photos.filter((ph) => filter === "all" || (filter === "unnamed" ? ph.unnamed
        : filter === "mine" ? ph.mine : ph.faces.some((f) => f.person === filter)));
      $("#grid").innerHTML = shown.map((ph) => {
        const names = [...new Set(ph.faces.map((f) => f.person).filter(Boolean))].map((k) => people[k]?.name).filter(Boolean);
        const tag = ph.unnamed ? `<span class="up-badge warn">${ph.faces.length ? "Name everyone" : "Tap to name"}</span>` : "";
        return `<li><button type="button" class="up-photo" data-photo="${ph.id}" aria-label="Photo: ${esc(names.join(", ") || "nobody named yet")}">
          <img src="${esc(ph.thumb_url)}" alt="" loading="lazy">${tag}${ph.favourite ? `<span class="up-fav" aria-hidden="true">★</span>` : ""}
          <span class="up-names">${esc(names.join(", "))}</span>${V.space && ph.added_by_name
            ? `<span class="up-by">${ph.mine ? "Added by you" : `Added by ${esc(ph.added_by_name)}`}</span>` : ""}</button></li>`;
      }).join("");
      $("#empty").hidden = V.photos.length > 0;
    }

    $("#filters").addEventListener("click", (e) => {
      const b = e.target.closest("[data-filter]");
      if (b) { filter = b.dataset.filter; render(); }
    });

    // -- people
    $("#add-person")?.addEventListener("submit", (e) => {
      e.preventDefault();
      const f = e.currentTarget;
      busy($("button", f), async () => {
        await api("POST", "/api/uploads/people", { name: f.name.value.trim(), birthday: f.birthday.value || null });
        toast(`${f.name.value.trim()} added.`);
        f.reset();
        await refresh();
      });
    });
    const pd = $("#person"), pf = $("#person-form");
    let editing = null;
    $("#people").addEventListener("click", (e) => {
      const b = e.target.closest("[data-person]");
      if (!b) return;
      editing = byId()[b.dataset.person];
      $("#person-title").textContent = editing.name;
      pf.name.value = editing.name;
      pf.birthday.value = /^\d{4}-\d{2}-\d{2}$/.test(editing.birthday || "") ? editing.birthday : "";
      pf.hide.checked = editing.hidden;
      pd.showModal();
    });
    pf.addEventListener("submit", (e) => {
      e.preventDefault();
      const body = { name: pf.name.value.trim(), hidden: pf.hide.checked };
      // A birthday without a year (set on the Birthdays page) stays unless the date box is used.
      if (pf.birthday.value || /^\d{4}-/.test(editing.birthday || "")) body.birthday = pf.birthday.value || "";
      busy($("button.primary", pf), async () => {
        await api("PUT", `/api/uploads/people/${editing.id}`, body);
        pd.close();
        await refresh();
      });
    });
    $("#delete-person").addEventListener("click", (e) => {
      if (!window.confirm(`Remove ${editing.name}? Their photos stay, with their face unnamed.`)) return;
      busy(e.currentTarget, async () => {
        await api("DELETE", `/api/uploads/people/${editing.id}`);
        pd.close();
        await refresh();
      });
    });
    $$("dialog [data-close]").forEach((b) => b.addEventListener("click", () => b.closest("dialog").close()));

    // -- uploading: one request per photo, so a big batch shows its progress and one bad file doesn't stop the rest
    async function upload(files) {
      files = [...files].filter((f) => f.type.startsWith("image/") || /\.(jpe?g|png|webp|tiff?)$/i.test(f.name));
      if (!files.length) return;
      const box = $("#up-progress"), bar = $(".bar span", box), msg = $(".msg", box);
      box.hidden = false;
      box.classList.remove("error");
      let added = 0, same = 0;
      const failed = [];
      for (const [i, f] of files.entries()) {
        msg.textContent = `Uploading ${i + 1} of ${files.length}: ${f.name}`;
        bar.style.width = `${(i / files.length) * 100}%`;
        try {
          const res = await fetch("/api/uploads/photos", { method: "POST", body: f,
            headers: { "Content-Type": f.type || "application/octet-stream", "X-Filename": encodeURIComponent(f.name), Accept: "application/json" } });
          const data = await res.json().catch(() => ({}));
          if (!res.ok) {
            failed.push(`${f.name}: ${data.error || `HTTP ${res.status}`}`);
            if (data.code === "storage_full") break;
          } else if (data.new) added += 1; else same += 1;
        } catch (e) {
          failed.push(`${f.name}: can't reach Paper Folk`);
        }
      }
      bar.style.width = "100%";
      const parts = [`${added} photo${added === 1 ? "" : "s"} added`];
      if (same) parts.push(`${same} already here`);
      msg.textContent = parts.join(", ") + (failed.length ? `. Not added: ${failed.join("; ")}` : ". Now tap each one to name who's in it.");
      box.classList.toggle("error", failed.length > 0 && !added);
      filter = added ? "unnamed" : filter;
      await refresh();
    }
    const card = $("#upload-card");
    if (card) {
      $("#files").addEventListener("change", (e) => { upload(e.target.files); e.target.value = ""; });
      card.addEventListener("dragover", (e) => { e.preventDefault(); card.classList.add("drop"); });
      card.addEventListener("dragleave", () => card.classList.remove("drop"));
      card.addEventListener("drop", (e) => { e.preventDefault(); card.classList.remove("drop"); upload(e.dataTransfer.files); });
    }
    if ($("#send")) sendFromMine(esc, refresh);

    // -- naming faces: circles over the photo, kept as boxes from 0 to 1 of the upright photo
    const tg = $("#tagger"), stage = $("#stage"), img = $("img", stage), panel = $("#panel"), size = $("#size");
    let photo = null, faces = [], sel = -1;
    const dims = () => ({ w: img.clientWidth, h: img.clientHeight });
    // circle <-> box: the radius is kept as a % of the photo's shorter side
    const toCircle = (b) => {
      const ar = photo.w / photo.h, short = Math.min(photo.w, photo.h);
      return { x: (b[0] + b[2]) / 2, y: (b[1] + b[3]) / 2, r: Math.max((b[2] - b[0]) * photo.w, (b[3] - b[1]) * photo.h) / 2 / short * 100, ar };
    };
    const toBox = (c) => {
      const short = Math.min(photo.w, photo.h), rx = (c.r / 100) * short / photo.w, ry = (c.r / 100) * short / photo.h;
      return [c.x - rx, c.y - ry, c.x + rx, c.y + ry].map((v) => Math.min(1, Math.max(0, +v.toFixed(5))));
    };
    function draw() {
      $$(".tag-face", stage).forEach((n) => n.remove());
      const { w, h } = dims(), short = Math.min(w, h), people = byId();
      faces.forEach((c, i) => {
        const d = document.createElement("button");
        d.type = "button";
        d.className = `tag-face${i === sel ? " on" : ""}${c.person ? "" : " unknown"}`;
        d.dataset.i = i;
        const r = (c.r / 100) * short;
        Object.assign(d.style, { left: `${c.x * w - r}px`, top: `${c.y * h - r}px`, width: `${2 * r}px`, height: `${2 * r}px` });
        d.innerHTML = `<span>${esc(c.person ? people[c.person]?.name || "?" : "Who?")}</span>`;
        d.setAttribute("aria-label", c.person ? people[c.person]?.name || "Someone" : "Face not named yet");
        stage.append(d);
      });
      panel.hidden = sel < 0;
      if (sel >= 0) {
        const c = faces[sel];
        size.value = c.r;
        $("#who").innerHTML = V.people.map((p) =>
          `<button type="button" class="chip${p.id === c.person ? " on" : ""}" data-who="${p.id}">${esc(p.name)}</button>`).join("") ||
          `<span class="muted small">Add the first person here:</span>`;
        $("#panel-hint").textContent = c.person ? "Tap another name to change it." : "Who is this?";
      }
    }
    $("#grid").addEventListener("click", (e) => {
      const b = e.target.closest("[data-photo]");
      if (!b) return;
      photo = V.photos.find((p) => p.id === b.dataset.photo);
      faces = photo.faces.map((f) => ({ ...toCircle(f.box), person: f.person }));
      sel = faces.findIndex((f) => !f.person);
      $("#favourite").checked = photo.favourite;
      $("#taken").value = (photo.taken || "").slice(0, 10);
      $("#save-tags").hidden = V.can_edit === false;
      $("#delete-photo").hidden = photo.can_delete === false;
      img.onload = draw;
      img.src = photo.preview_url;
      tg.showModal();
      if (img.complete) draw();
    });
    addEventListener("resize", () => tg.open && draw());

    // Pointer handling: tap empty space = new face; drag a circle = move it; two fingers = resize.
    const pts = new Map();
    let drag = null, pinch = null, moved = false;
    stage.addEventListener("pointerdown", (e) => {
      e.preventDefault();
      stage.setPointerCapture(e.pointerId);
      pts.set(e.pointerId, { x: e.clientX, y: e.clientY });
      if (pts.size === 2 && sel >= 0) {
        const [a, b2] = [...pts.values()];
        pinch = { d: Math.hypot(a.x - b2.x, a.y - b2.y) || 1, r: faces[sel].r };
        drag = null;
        return;
      }
      const hit = e.target.closest(".tag-face");
      moved = false;
      if (hit) {
        sel = +hit.dataset.i;
        drag = { x: e.clientX, y: e.clientY, c: { ...faces[sel] } };
        draw();
      } else drag = { x: e.clientX, y: e.clientY, add: true };
    });
    stage.addEventListener("pointermove", (e) => {
      if (!pts.has(e.pointerId)) return;
      pts.set(e.pointerId, { x: e.clientX, y: e.clientY });
      if (pinch && pts.size === 2) {
        const [a, b2] = [...pts.values()];
        faces[sel].r = Math.min(45, Math.max(2, pinch.r * (Math.hypot(a.x - b2.x, a.y - b2.y) / pinch.d)));
        return draw();
      }
      if (!drag || drag.add) return;
      const { w, h } = dims(), dx = (e.clientX - drag.x) / w, dy = (e.clientY - drag.y) / h;
      if (Math.abs(dx) + Math.abs(dy) > 0.005) moved = true;
      faces[sel].x = Math.min(1, Math.max(0, drag.c.x + dx));
      faces[sel].y = Math.min(1, Math.max(0, drag.c.y + dy));
      draw();
    });
    const up = (e) => {
      pts.delete(e.pointerId);
      if (pinch) { if (!pts.size) pinch = null; return; }
      if (drag && drag.add && faces.length < 40) {
        const r = img.getBoundingClientRect();
        const x = (e.clientX - r.left) / r.width, y = (e.clientY - r.top) / r.height;
        if (x >= 0 && x <= 1 && y >= 0 && y <= 1) {
          faces.push({ x, y, r: 9, person: null });
          sel = faces.length - 1;
          draw();
        }
      }
      drag = null;
    };
    stage.addEventListener("pointerup", up);
    stage.addEventListener("pointercancel", (e) => { pts.delete(e.pointerId); drag = null; pinch = null; });
    size.addEventListener("input", () => { if (sel >= 0) { faces[sel].r = +size.value; draw(); } });
    $("#who").addEventListener("click", (e) => {
      const b = e.target.closest("[data-who]");
      if (!b || sel < 0) return;
      faces[sel].person = b.dataset.who;
      sel = faces.findIndex((f) => !f.person);   // on to the next unnamed face
      draw();
    });
    $("#remove-face").addEventListener("click", () => {
      if (sel < 0) return;
      faces.splice(sel, 1);
      sel = -1;
      draw();
    });
    $("#new-person").addEventListener("submit", (e) => {
      e.preventDefault();
      const f = e.currentTarget, name = f.name.value.trim();
      if (!name || sel < 0) return;
      busy($("button", f), async () => {
        const { data } = await api("POST", "/api/uploads/people", { name });
        V = (await api("GET", "/api/uploads")).data;
        faces[sel].person = data.id;
        f.reset();
        sel = faces.findIndex((x) => !x.person);
        draw();
      });
    });
    $("#save-tags").addEventListener("click", (e) => busy(e.currentTarget, async () => {
      await api("PUT", `/api/uploads/photos/${photo.id}`, {
        faces: faces.map((c) => ({ box: toBox(c), person: c.person || null })),
        favourite: $("#favourite").checked,
        // only a changed date: the box shows the day, the photo may know the time too
        taken: $("#taken").value !== (photo.taken || "").slice(0, 10) ? $("#taken").value : undefined,
      });
      tg.close();
      await refresh();
    }));
    $("#delete-photo").addEventListener("click", (e) => {
      if (!window.confirm("Delete this photo from Paper Folk? Calendars and cards that use it will pick another.")) return;
      busy(e.currentTarget, async () => {
        await api("DELETE", `/api/uploads/photos/${photo.id}`);
        tg.close();
        await refresh();
      });
    });

    render();
  };

  /* Shared spaces: the switcher in the header and the banner's "Switch to My things", on every page. */
  document.addEventListener("click", (e) => {
    const b = e.target.closest("[data-space]");
    if (!b || b.closest("#spaces")) return;
    busy(b, async () => {
      await api("POST", "/api/spaces/switch", { id: b.dataset.space || null });
      // The page you're on may not exist in the other space: go home, unless it's one of your own pages.
      const own = /^\/(settings|spaces|admin|help)(\/|$)/.test(location.pathname);
      if (own) location.reload(); else location.href = "/";
    });
  });
  document.addEventListener("click", (e) => {
    const pick = $("#space-pick");
    if (pick && pick.open && !pick.contains(e.target)) pick.open = false;
  });

  Pages.spaces = function () {
    const esc = (t) => String(t ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
    const size = (b) => (b < 1024 * 1024 ? "under 1 MB" : b < 1024 ** 3 ? `${Math.round(b / 1024 ** 2)} MB` : `${(b / 1024 ** 3).toFixed(1)} GB`);
    const gb = (mb) => (mb ? `${+(mb / 1024).toFixed(1)} GB` : "no limit");
    const box = $("#spaces"), form = $("#new-space");
    const roles = { owner: "Owner", editor: "Editor", reviewer: "Reviewer" };

    function card(sp, current) {
      const owner = sp.role === "owner";
      return `<section class="card narrow space-card" data-id="${esc(sp.id)}" data-name="${esc(sp.name)}">
        <h2>${esc(sp.name)} ${sp.id === current ? '<span class="tag ok">chosen</span>' : ""}</h2>
        <p class="muted small">You're ${sp.role === "owner" ? "the owner" : sp.role === "editor" ? "an editor" : "a reviewer"}.
          Photos: ${size(sp.used)} of ${gb(sp.quota_mb)} (the admin sets the limit).</p>
        <p class="row">${sp.id === current ? "" : `<button type="button" class="btn small primary" data-act="use">Open this space</button>`}
          ${owner ? `<button type="button" class="btn small" data-act="rename">Rename</button>` : ""}
          ${owner ? `<button type="button" class="btn small danger" data-act="delete">Delete the space</button>`
                  : `<button type="button" class="btn small" data-act="leave">Leave</button>`}</p>
        <h3>People</h3>
        <ul class="space-members">${sp.members.map((m) => `
          <li data-uid="${esc(m.id)}" data-who="${esc(m.name)}"><span><span><b>${esc(m.name)}</b>${m.you ? " (you)" : ""}</span>
            ${m.email ? `<span class="muted small">${esc(m.email)}</span>` : ""}</span>
            ${owner && !m.you ? `<select data-act="role" aria-label="${esc(m.name)}'s role">${Object.entries(roles).map(([k, v]) =>
                `<option value="${k}" ${k === m.role ? "selected" : ""}>${k === "owner" ? "Owner (hand over)" : v}</option>`).join("")}</select>
              <button type="button" class="btn mini" data-act="remove">Remove</button>`
              : `<span class="tag">${esc(m.role_label)}</span>`}</li>`).join("")}</ul>
        ${owner ? `<form class="row add-member" autocomplete="off">
          <label>Add someone by email <input name="email" type="email" required maxlength="254" placeholder="they sign in with this"></label>
          <label>As <select name="role"><option value="editor">Editor</option><option value="reviewer">Reviewer</option></select></label>
          <button class="btn small">Add</button></form>` : ""}
      </section>`;
    }

    async function load() {
      const { data } = await api("GET", "/api/spaces");
      if (!data.spaces.length) {
        box.innerHTML = '<p class="muted narrow">You\'re not in any spaces yet. Make one below, or ask someone to add you to theirs.</p>';
        return;
      }
      const full = await Promise.all(data.spaces.map((s) => api("GET", `/api/spaces/${s.id}`).then((r) => r.data)));
      box.innerHTML = full.map((sp) => card(sp, data.current)).join("");
    }

    box.addEventListener("click", (e) => {
      const b = e.target.closest("button[data-act]");
      if (!b) return;
      const c = b.closest(".space-card"), id = c.dataset.id, name = c.dataset.name;
      busy(b, async () => {
        const act = b.dataset.act;
        if (act === "use") {
          await api("POST", "/api/spaces/switch", { id });
          location.href = "/";
          return;
        }
        if (act === "rename") {
          const v = prompt("A new name for the space:", name);
          if (!v || !v.trim()) return;
          await api("PUT", `/api/spaces/${id}`, { name: v.trim() });
        } else if (act === "delete") {
          const v = prompt(`This deletes ${name} for everyone: its calendars, cards and photos. It can't be undone.\n\nType the space's name to delete it:`);
          if (v === null) return;
          await api("DELETE", `/api/spaces/${id}`, { name: v });
          toast(`${name} deleted.`);
        } else if (act === "leave") {
          if (!confirm(`Leave ${name}? The photos you added stay in it.`)) return;
          const me = $("li", c) && [...$$("li", c)].find((li) => li.textContent.includes("(you)"));
          await api("DELETE", `/api/spaces/${id}/members/${me.dataset.uid}`);
          toast(`You've left ${name}.`);
        } else if (act === "remove") {
          const li = b.closest("li");
          if (!confirm(`Take ${li.dataset.who} out of ${name}? The photos they added stay.`)) return;
          await api("DELETE", `/api/spaces/${id}/members/${li.dataset.uid}`);
        }
        await load();
      });
    });
    box.addEventListener("change", (e) => {
      const sel = e.target.closest("select[data-act=role]");
      if (!sel) return;
      const li = sel.closest("li"), c = sel.closest(".space-card");
      if (sel.value === "owner" && !confirm(`Make ${li.dataset.who} the owner of ${c.dataset.name}? You'll become an editor.`)) {
        load();
        return;
      }
      busy(sel, async () => {
        await api("PUT", `/api/spaces/${c.dataset.id}/members/${li.dataset.uid}`, { role: sel.value });
        toast("Saved.");
        await load();
      });
    });
    box.addEventListener("submit", (e) => {
      const f = e.target.closest("form.add-member");
      if (!f) return;
      e.preventDefault();
      const c = f.closest(".space-card");
      busy($("button", f), async () => {
        await api("POST", `/api/spaces/${c.dataset.id}/members`, { email: f.email.value.trim(), role: f.role.value });
        toast("Added. They'll see the space at the top of their pages.");
        await load();
      });
    });
    form.addEventListener("submit", (e) => {
      e.preventDefault();
      busy($("button", form), async () => {
        await api("POST", "/api/spaces", { name: form.name.value.trim() });
        location.reload();     // the new space is chosen: the header shows it
      });
    });
    load().catch((err) => (box.innerHTML = `<p class="banner error">${esc(err.message)}</p>`));
  };

  /* A space's Photos page: copy photos from your own library into the space. */
  function sendFromMine(esc, refresh) {
    const dlg = $("#send"), grid = $("#send-grid"), more = $("#send-more"), go = $("#send-go");
    const who = $("#send-person"), album = $("#send-album"), fav = $("#send-fav");
    const chosen = new Set();
    let next = null, loaded = false;
    const SID = document.body.dataset.spaceId;
    const count = () => {
      $("span", go).textContent = chosen.size;
      go.disabled = !chosen.size;
    };
    async function page(fresh) {
      const q = new URLSearchParams();
      if (who.value) q.set("person", who.value);
      if (album.value) q.set("album", album.value);
      if (fav.checked) q.set("favourites", "true");
      if (!fresh && next) q.set("before", next);
      if (fresh) grid.innerHTML = '<li class="muted">Loading…</li>';
      const { data } = await api("GET", `/api/spaces/mine/photos?${q}`);
      if (data.people && !loaded) {
        loaded = true;
        who.insertAdjacentHTML("beforeend", data.people.map((p) => `<option value="${esc(p.id)}">${esc(p.name)}</option>`).join(""));
        if (data.albums.length) {
          album.insertAdjacentHTML("beforeend", data.albums.map((a) => `<option value="${esc(a.id)}">${esc(a.name)}</option>`).join(""));
          $("#send-album-l").hidden = false;
        }
        $("#send-from").firstChild.textContent = `Your own photos, from ${data.source}. `;
      }
      const html = data.photos.map((p) => `<li><button type="button" class="send-photo${chosen.has(p.id) ? " on" : ""}" data-id="${esc(p.id)}"
          aria-pressed="${chosen.has(p.id)}" aria-label="Photo${p.taken ? " from " + esc(p.taken.slice(0, 10)) : ""}">
          <img src="${esc(p.thumb_url)}" alt="" loading="lazy"><span class="tick" aria-hidden="true">✓</span></button></li>`).join("");
      if (fresh) grid.innerHTML = html || '<li class="muted">No photos here.</li>';
      else grid.insertAdjacentHTML("beforeend", html);
      next = data.next;
      more.hidden = !data.more;
    }
    const reload = () => page(true).catch((e) => (grid.innerHTML = `<li class="banner error">${esc(e.message)}</li>`));
    $("#send-open").addEventListener("click", () => {
      dlg.showModal();
      if (!loaded) reload();
    });
    [who, album, fav].forEach((el) => el.addEventListener("change", reload));
    more.addEventListener("click", () => busy(more, () => page(false)));
    grid.addEventListener("click", (e) => {
      const b = e.target.closest(".send-photo");
      if (!b) return;
      const id = b.dataset.id, on = !chosen.has(id);
      if (on && chosen.size >= 200) return toast("At most 200 at a time.", "error");
      on ? chosen.add(id) : chosen.delete(id);
      b.classList.toggle("on", on);
      b.setAttribute("aria-pressed", on);
      count();
    });
    go.addEventListener("click", () => busy(go, async () => {
      const box = $("#send-progress");
      const { data: job } = await api("POST", `/api/spaces/${SID}/photos`, {
        ids: [...chosen], names: $("#send-names").checked, birthdays: $("#send-bdays").checked });
      const done = await follow(job, box);
      const r = done.result || {};
      const parts = [`${r.added} photo${r.added === 1 ? "" : "s"} added`];
      if (r.same) parts.push(`${r.same} already here`);
      if (r.people) parts.push(`${r.people} ${r.people === 1 ? "person" : "people"} named`);
      $(".msg", box).textContent = parts.join(", ") + (r.failed && r.failed.length ? `. Not added: ${r.failed.join("; ")}` : ".");
      box.classList.toggle("error", !!(r.failed && r.failed.length) && !r.added);
      chosen.clear();
      count();
      $$(".send-photo.on", grid).forEach((b) => { b.classList.remove("on"); b.setAttribute("aria-pressed", "false"); });
      toast(parts[0] + ".");
      await refresh();
    }));
  }

  /* People and limits: the spaces everyone has made, and their storage. */
  async function adminSpaces(esc, gb, used) {
    const box = $("#admin-spaces");
    if (!box) return;
    const { data } = await api("GET", "/api/admin/spaces");
    $("#space-default").value = +(data.default_quota_mb / 1024).toFixed(1);
    box.innerHTML = data.spaces.length ? `<ul class="adm-users">${data.spaces.map((s) => `
      <li data-id="${esc(s.id)}" data-name="${esc(s.name)}"><div class="who"><b>${esc(s.name)}</b>
        <span class="muted small">owner ${esc(s.owner)} · ${s.members} ${s.members === 1 ? "person" : "people"}</span></div>
        <div class="muted small">${used(s.used)} of ${gb(s.quota_mb)} used${s.custom_quota ? " (its own limit)" : ""}</div>
        <div class="acts"><button class="btn mini" data-sp="quota">Storage</button>
          <button class="btn mini danger" data-sp="delete">Delete</button></div></li>`).join("")}</ul>`
      : '<p class="muted">Nobody has made a space yet.</p>';
  }
  function adminSpacesEvents(esc, gb, used) {
    const box = $("#admin-spaces");
    if (!box) return;
    box.addEventListener("click", (e) => {
      const b = e.target.closest("[data-sp]");
      if (!b) return;
      const li = b.closest("li"), id = li.dataset.id, name = li.dataset.name;
      busy(b, async () => {
        if (b.dataset.sp === "quota") {
          const v = prompt(`Photo storage for ${name}, in GB (0 for no limit; leave empty for the default):`);
          if (v === null || (v.trim() !== "" && isNaN(+v))) return;
          await api("PUT", `/api/admin/spaces/${id}`, { quota_mb: v.trim() === "" ? -1 : Math.round(+v * 1024) });
        } else {
          if (!confirm(`Delete the space ${name} for everyone in it, with its calendars, cards and photos? This can't be undone.`)) return;
          await api("DELETE", `/api/admin/spaces/${id}`);
          toast(`${name} deleted.`);
        }
        await adminSpaces(esc, gb, used);
      });
    });
  }

  window.Pages = Pages;
})();
