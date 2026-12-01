"""Server-rendered HTML pages (Jinja2) for the web UI."""

from __future__ import annotations

import datetime as dt
import os

from fastapi import Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from .. import __version__
from ..client import ImmichError
from ..dates import MONTHS
from ..ai.providers import CATALOGUE
from ..render import ACCENTS
from ..builder import FILLERS
from ..render_double import FORMATS
from .jobs import friendly_error
from .service import NotConfigured, check_month, check_year

HERE = os.path.dirname(__file__)
FORMAT_CHOICES = {"a4": "A4 portrait (one page per month)",
                  **{k: f"{v[0]} – Vistaprint-style" for k, v in FORMATS.items()}}


def register_pages(app, svc):
    templates = Jinja2Templates(directory=os.path.join(HERE, "templates"))
    templates.env.globals.update(version=__version__, MONTHS=MONTHS, ACCENTS=ACCENTS,
                                 this_month=lambda: dt.date.today().month)
    app.mount("/static", StaticFiles(directory=os.path.join(HERE, "static")), name="static")

    def next_year():
        return dt.date.today().year + 1

    def frame(fmt):
        """CSS px size of one preview 'page' (double formats show photo + days stacked)."""
        return (1123, 1587) if fmt in FORMATS else (794, 1123)

    def page(request, name, active, year=None, **ctx):
        s = svc.settings.public()
        return templates.TemplateResponse(request, name, {
            "active": active, "year": year or next_year(), "configured": bool(
                s["immich_url"] and s["has_key"]), **ctx})

    def immich_error(e):
        if isinstance(e, NotConfigured):
            return str(e)
        return friendly_error(e)

    @app.get("/", include_in_schema=False)
    def home():
        s = svc.settings.public()
        if not (s["immich_url"] and s["has_key"]):
            return RedirectResponse("/settings", status_code=303)
        return RedirectResponse(f"/calendar/{next_year()}", status_code=303)

    @app.get("/settings", response_class=HTMLResponse, include_in_schema=False)
    def settings_page(request: Request):
        return page(request, "settings.html", "settings", settings=svc.settings.public(),
                    ai=svc.settings.ai_public(), catalogue=CATALOGUE)

    @app.get("/people", response_class=HTMLResponse, include_in_schema=False)
    def people_page(request: Request, year: int | None = None):
        year = check_year(year or next_year())
        data, error = None, None
        try:
            data = svc.people_overview(year)
        except (ImmichError, NotConfigured) as e:
            error = immich_error(e)
        people = data["people"] if data else []
        return page(request, "people.html", "people", year=year, error=error,
                    people=[p for p in people if not p["missing_dob"]],
                    missing=[p for p in people if p["missing_dob"] and not p["dismissed"]],
                    dismissed=[p for p in people if p["dismissed"]],
                    groups=data["groups"] if data else svc.groups.load()["groups"])

    @app.get("/calendar", include_in_schema=False)
    def calendar_redirect(year: int | None = None):
        return RedirectResponse(f"/calendar/{check_year(year or next_year())}", status_code=303)

    @app.get("/calendar/{year}", response_class=HTMLResponse, include_in_schema=False)
    def calendar_page(request: Request, year: int):
        year = check_year(year)
        summary = svc.summary(year)
        pages = []
        if summary["generated_at"]:
            offset = 1 if summary["options"].get("cover", True) else 0
            if offset:
                pages.append({"index": 0, "label": "Cover", "month": None})
            for m in summary["months"]:
                pages.append({"index": m["month"] - 1 + offset, "label": m["name"],
                              "month": m["month"], "info": m})
        fw, fh = frame(summary["options"].get("format", "a4"))
        return page(request, "calendar.html", "calendar", year=year, s=summary, pages=pages,
                    frame_w=fw, frame_h=fh, formats=FORMAT_CHOICES, fillers=FILLERS)

    @app.get("/calendar/{year}/month/{month}", response_class=HTMLResponse,
             include_in_schema=False)
    def month_page(request: Request, year: int, month: int):
        year, month = check_year(year), check_month(month)
        summary = svc.summary(year)
        if not summary["generated_at"]:
            return RedirectResponse(f"/calendar/{year}", status_code=303)
        offset = 1 if summary["options"].get("cover", True) else 0
        fw, fh = frame(summary["options"].get("format", "a4"))
        return page(request, "month.html", "calendar", year=year, s=summary, accent_month=month,
                    m=summary["months"][month - 1], page_index=month - 1 + offset,
                    frame_w=fw, frame_h=fh)

    @app.get("/calendar/{year}/ai", response_class=HTMLResponse, include_in_schema=False)
    def ai_page(request: Request, year: int):
        year = check_year(year)
        summary = svc.summary(year)
        if not summary["generated_at"]:
            return RedirectResponse(f"/calendar/{year}", status_code=303)
        return page(request, "ai.html", "calendar", year=year, s=summary, ai=svc.ai_overview(year),
                    providers=svc.settings.ai_public())

    @app.get("/help/ai", response_class=HTMLResponse, include_in_schema=False)
    def ai_help(request: Request):
        return page(request, "help_ai.html", "settings", catalogue=CATALOGUE)

    @app.get("/exports", response_class=HTMLResponse, include_in_schema=False)
    def exports_page(request: Request, year: int | None = None):
        year = check_year(year or next_year())
        summary = svc.summary(year)
        return page(request, "exports.html", "exports", year=year, s=summary,
                    exports=svc.exports(), formats=FORMAT_CHOICES)
