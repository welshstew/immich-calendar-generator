/* Immich Family Calendar: small plain-JS layer over the JSON API. */
(function () {
  "use strict";
  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));
  const YEAR = document.body.dataset.year;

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
          show(`✓ Connected to ${data.server} as ${data.user}. ${data.named_people} named people found.`, true);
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
      include_hidden: form.include_hidden.checked,
      album_prefix: form.album_prefix.value.trim(),
      format: form.format.value,
    });
    const saveOptions = () => api("PUT", `/api/calendars/${YEAR}/options`, optionValues());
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
    const root = $(".layout.month"), M = root.dataset.month;
    const base = `/api/calendars/${YEAR}/months/${M}`;
    const dlg = $("#picker");

    $("#reshuffle").addEventListener("click", (e) =>
      busy(e.target, async () => {
        e.target.textContent = "Reshuffling…";
        await api("POST", `${base}/reshuffle`);
        location.reload();
      })
    );

    $(".strip").addEventListener("click", async (e) => {
      const btn = e.target.closest("button");
      if (!btn) return;
      const li = btn.closest("li");
      if (btn.dataset.pin !== undefined) {
        busy(btn, async () => {
          await api("POST", `${base}/pin`, { asset_id: li.dataset.id, pinned: !li.classList.contains("pinned") });
          location.reload();
        });
      } else if (btn.dataset.swap !== undefined) {
        openPicker(li.dataset.index);
      }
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
      if (data.source === "people") {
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
        : data.source === "album" ? "Photos from this month's album. Click one to use it."
        : "Random favourites. Click one to use it.";
      ul.innerHTML = "";
      if (!data.candidates.length) ul.innerHTML = "<li class='muted'>No other photos found.</li>";
      data.candidates.forEach((c) => {
        const li = document.createElement("li");
        const b = document.createElement("button");
        b.type = "button";
        b.title = c.favourite ? "Favourite" : "";
        b.innerHTML = `<img src="${c.thumb_url}" alt="" loading="lazy">${c.favourite ? "<span>★</span>" : ""}`;
        b.onclick = () =>
          busy(b, async () => {
            await api("POST", `${base}/swap`, { index: parseInt(index, 10), asset_id: c.id });
            location.reload();
          });
        li.append(b);
        ul.append(li);
      });
    }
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
