/* Immich Family Calendar: small plain-JS layer over the JSON API. */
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

    /* ---- Move & zoom editor. cropCss() mirrors immichcal.render.crop_style(). ---- */
    const adj = $("#adjust"), box = $(".adj-box", adj), pic = $("img", box);
    const zoomIn = $("input[type=range]", adj), zoomOut = $("output", adj);
    let A = null;  // {index, id, x, y, zoom}

    function cropCss(x, y, z) {
      let css = `object-fit:cover;width:100%;height:100%;object-position:${x}% ${y}%`;
      if (z > 1.0001) {
        const k = 1 - 1 / z;
        css += `;transform-origin:${x}% ${y}%;transform:scale(${z})` +
               `;clip-path:inset(${y * k}% ${(100 - x) * k}% ${(100 - y) * k}% ${x * k}%)`;
      }
      return css;
    }
    function drawAdjust() {
      pic.style.cssText = cropCss(A.x, A.y, A.zoom);
      zoomIn.value = A.zoom;
      zoomOut.textContent = `${A.zoom.toFixed(1)}×`;
    }
    function openAdjust(li) {
      const index = parseInt(li.dataset.index, 10);
      const c = JSON.parse(li.dataset.crop || "null") || { x: 50, y: 50, zoom: 1 };
      A = { index, id: li.dataset.id, x: c.x, y: c.y, zoom: c.zoom };
      // Same shape as the photo's cell on the page.
      let ratio = 4 / 3;
      const cell = frame.contentDocument && frame.contentDocument.querySelectorAll(".collage img")[index];
      if (cell) {
        const r = cell.getBoundingClientRect();
        if (r.width && r.height) ratio = r.width / r.height;
      }
      const w = Math.min(760, innerWidth * 0.86, innerHeight * 0.6 * ratio);
      box.style.width = `${w}px`;
      box.style.height = `${w / ratio}px`;
      $(".slot", adj).textContent = `#${index + 1}`;
      pic.src = `/img/preview/${A.id}`;
      drawAdjust();
      adj.showModal();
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
      drawAdjust();
    });
    const endDrag = () => { drag = null; box.classList.remove("dragging"); };
    box.addEventListener("pointerup", endDrag);
    box.addEventListener("pointercancel", endDrag);
    box.addEventListener("wheel", (e) => {
      e.preventDefault();
      A.zoom = Math.min(3, Math.max(1, A.zoom * Math.exp(-e.deltaY * 0.0015)));
      drawAdjust();
    }, { passive: false });
    zoomIn.addEventListener("input", () => { A.zoom = parseFloat(zoomIn.value); drawAdjust(); });
    $("[data-reset]", adj).addEventListener("click", () => { Object.assign(A, { x: 50, y: 50, zoom: 1 }); drawAdjust(); });
    $("[data-save]", adj).addEventListener("click", () => {
      adj.close();
      const body = { asset_id: A.id, x: +A.x.toFixed(2), y: +A.y.toFixed(2), zoom: +A.zoom.toFixed(3) };
      edit(async () => (await api("POST", `${base}/crop`, body)).data, "Saving…");
    });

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

  window.Pages = Pages;
})();
