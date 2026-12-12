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
    const old = btn.textContent;
    btn.disabled = true;
    btn.classList.add("busy");
    try {
      return await fn();
    } catch (e) {
      toast(e.message, "error");
    } finally {
      btn.disabled = false;
      btn.classList.remove("busy");
      btn.textContent = old;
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
    let drag = null;
    box.addEventListener("pointerdown", (e) => {
      drag = { x: e.clientX, y: e.clientY };
      box.setPointerCapture(e.pointerId);
      box.classList.add("dragging");
    });
    box.addEventListener("pointermove", (e) => {
      if (!drag) return;
      const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
      drag = { x: e.clientX, y: e.clientY };
      const kx = pxPerPercent("x"), ky = pxPerPercent("y");
      if (kx > 0.01) A.x = Math.min(100, Math.max(0, A.x - dx / kx));
      if (ky > 0.01) A.y = Math.min(100, Math.max(0, A.y - dy / ky));
      draw();
    });
    const endDrag = () => { drag = null; box.classList.remove("dragging"); };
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
    const form = $("#settings"), out = $("#result");
    const values = () => ({
      immich_url: form.immich_url.disabled ? null : form.immich_url.value.trim(),
      api_key: form.api_key.disabled ? null : form.api_key.value.trim() || null,
      insecure: form.insecure.checked,
    });
    const show = (text, ok) => {
      out.hidden = false;
      out.textContent = text;
      out.className = `result ${ok ? "ok" : "error"}`;
    };
    $("#test").addEventListener("click", (e) =>
      busy(e.target, async () => {
        e.target.textContent = "Testing…";
        try {
          const { data } = await api("POST", "/api/settings/test", values());
          show(`Connected to ${data.server} as ${data.user}. ${data.named_people} named people found.`, true);
        } catch (err) {
          show(`✗ ${err.message}`, false);
        }
      })
    );
    form.addEventListener("submit", (e) => {
      e.preventDefault();
      busy($("button[type=submit]", form), async () => {
        const { data } = await api("POST", "/api/settings", values());
        form.api_key.value = "";
        form.api_key.placeholder = data.api_key_masked || form.api_key.placeholder;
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
      title: form.title.value.trim(),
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
      if (!doc) return;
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
      if (btn.dataset.cycle !== undefined) cycle(li.dataset.index);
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
          const { data } = await api("POST", `/api/calendars/${YEAR}/vistaprint`, { format: b.dataset.vistaprint });
          const job = await follow(data, $("#vp-progress"));
          toast(`Saved ${job.result.files.join(" and ")}`);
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
        const { data } = await api("POST", "/api/decks", { name: e.target.name.value.trim() });
        location.href = `/cards/${data.id}`;
      });
    });
  };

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
      if (window.confirm("Pick new photos for every card? Pinned cards keep theirs.")) run(e.currentTarget, true);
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
    }
    if (V.job && V.job.kind === "deck-export" && $("#ex-progress"))
      follow(V.job, $("#ex-progress")).then(() => location.reload()).catch((err) => toast(err.message, "error"));

    /* ---- one card: person, photo, pin, move & zoom ---- */
    const dlg = $("#card-dlg"), sel = $(".cd-person", dlg), cands = $(".cands", dlg);
    const names = Object.fromEntries($$("option", sel).filter((o) => o.value).map((o) => [o.value, o.textContent]));
    let cur = null, working = false;
    const adjust = moveZoom($("#adjust"), (A) => change({ crop: { x: A.x, y: A.y, zoom: A.zoom } }));

    async function change(body, method = "PUT", url = null) {
      if (working) return;
      working = true;
      dlg.classList.add("busy");
      try {
        V = (await api(method, url || `${base}/cards/${cur}`, body)).data;
        refreshTile(cur);
        showCard();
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
        const ids = [...new Set([...people, ...V.cards.map((c) => c.person).filter(Boolean)])];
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
    async function change(body) {
      try {
        V = (await api("PUT", `${base}/slots/${cur}`, body)).data;
        dirty = true;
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

  window.Pages = Pages;
})();
