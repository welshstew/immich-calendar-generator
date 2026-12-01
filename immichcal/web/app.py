"""FastAPI application: JSON API, image proxy, previews and exports."""

from __future__ import annotations

import base64
import datetime as dt
import logging
import os
import re

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from pydantic import BaseModel

from .. import __version__
from ..ai.providers import CATALOGUE, AIError
from ..client import AuthError, ImmichError, UnreachableError
from .config import Paths
from .jobs import friendly_error
from .service import Busy, NotConfigured, NotFound, Service

log = logging.getLogger("immichcal.web")


# --------------------------------------------------------------------------- bodies
class SettingsIn(BaseModel):
    immich_url: str | None = None
    api_key: str | None = None
    insecure: bool | None = None


class SelectionIn(BaseModel):
    include: list[str] = []
    exclude: list[str] = []
    group_id: str | None = None
    selected: bool | None = None


class GroupIn(BaseModel):
    name: str


class PersonGroupsIn(BaseModel):
    group_ids: list[str]


class DismissIn(BaseModel):
    dismissed: bool


class DismissManyIn(BaseModel):
    ids: list[str]
    dismissed: bool


class OptionsIn(BaseModel):
    title: str | None = None
    photos: int | None = None
    monday_first: bool | None = None
    show_ages: bool | None = None
    cover: bool | None = None
    favourites_first: bool | None = None
    album_prefix: str | None = None
    filler: str | None = None
    filler_album: str | None = None
    format: str | None = None
    ai_enabled: bool | None = None


class GenerateIn(BaseModel):
    fresh: bool = False


class SwapIn(BaseModel):
    index: int
    asset_id: str


class IndexIn(BaseModel):
    index: int


class ApproveIn(BaseModel):
    approved: bool = True


class FinalizeIn(BaseModel):
    finalized: bool = True


class AIProviderIn(BaseModel):
    enabled: bool | None = None
    api_key: str | None = None
    model: str | None = None
    base_url: str | None = None


class AISetIn(BaseModel):
    name: str | None = None
    prompt: str | None = None
    provider: str | None = None
    photos: list[str] | None = None
    variants: int | None = None


class AIChooseIn(BaseModel):
    asset_id: str
    variant_id: str | None = None


class CropIn(BaseModel):
    asset_id: str
    x: float = 50.0
    y: float = 50.0
    zoom: float = 1.0


class PinIn(BaseModel):
    asset_id: str
    pinned: bool = True


class ExportIn(BaseModel):
    pdf: bool = True
    printer: str | None = None   # "youloveprint" | "doxzoo": print-ready PDF with bleed
    format: str | None = None    # "a4-double" | "a3-double" (printer exports only)


class VistaprintIn(BaseModel):
    format: str = "a4-double"


def default_year():
    return dt.date.today().year + 1


# --------------------------------------------------------------------------- app
def create_app(service: Service | None = None) -> FastAPI:
    svc = service or Service(Paths.from_env(), font_css=load_bundled_fonts(embed=True),
                             preview_font_css=load_bundled_fonts(embed=False))
    app = FastAPI(title="Immich Family Calendar", version=__version__,
                  docs_url="/api/docs", openapi_url="/api/openapi.json")
    app.state.service = svc

    def err(status, message, code):
        return JSONResponse({"error": message, "code": code}, status_code=status)

    @app.exception_handler(NotConfigured)
    async def _nc(_r: Request, e: NotConfigured):
        return err(400, str(e), "not_configured")

    @app.exception_handler(AuthError)
    async def _auth(_r: Request, e: AuthError):
        return err(502, friendly_error(e), "immich_auth")

    @app.exception_handler(UnreachableError)
    async def _unreach(_r: Request, e: UnreachableError):
        return err(502, friendly_error(e), "immich_unreachable")

    @app.exception_handler(ImmichError)
    async def _immich(_r: Request, e: ImmichError):
        return err(502, str(e), "immich_error")

    @app.exception_handler(AIError)
    async def _ai(_r: Request, e: AIError):
        return err(422 if e.refused else 502, str(e), "ai_refused" if e.refused else "ai_error")

    @app.exception_handler(NotFound)
    async def _nf(_r: Request, e: NotFound):
        return err(404, e.args[0] if e.args else "Not found", "not_found")

    @app.exception_handler(KeyError)
    async def _ke(_r: Request, e: KeyError):
        return err(404, e.args[0] if e.args else "Not found", "not_found")

    @app.exception_handler(Busy)
    async def _busy(_r: Request, e: Busy):
        return err(409, str(e), "busy")

    @app.exception_handler(ValueError)
    async def _ve(_r: Request, e: ValueError):
        return err(400, str(e), "invalid")

    # -- health ------------------------------------------------------------ #
    @app.get("/healthz")
    def healthz():
        return {"ok": True, "version": __version__}

    # -- settings ---------------------------------------------------------- #
    @app.get("/api/settings")
    def get_settings():
        return svc.settings.public()

    @app.post("/api/settings")
    def save_settings(body: SettingsIn):
        return svc.settings.save(body.immich_url, body.api_key, body.insecure)

    @app.post("/api/settings/test")
    def test_settings(body: SettingsIn):
        """Test the given (unsaved) values, falling back to the saved ones."""
        return svc.test_connection(body.immich_url, body.api_key, body.insecure)

    # -- people & groups --------------------------------------------------- #
    @app.get("/api/people")
    def people(year: int | None = None):
        return svc.people_overview(year or default_year())

    @app.post("/api/calendars/{year}/selection")
    def selection(year: int, body: SelectionIn):
        if body.group_id is not None and body.selected is None:
            raise ValueError("selected is required with group_id")
        return {"excluded": svc.set_selection(year, body.include, body.exclude,
                                              body.group_id, body.selected)}

    @app.get("/api/groups")
    def groups():
        return svc.groups.load()

    @app.post("/api/groups")
    def create_group(body: GroupIn):
        return svc.groups.create(body.name)

    @app.put("/api/groups/{gid}")
    def rename_group(gid: str, body: GroupIn):
        return svc.groups.rename(gid, body.name)

    @app.delete("/api/groups/{gid}")
    def delete_group(gid: str):
        svc.groups.delete(gid)
        return {"ok": True}

    @app.put("/api/people/{pid}/groups")
    def person_groups(pid: str, body: PersonGroupsIn):
        return {"groups": svc.groups.set_person_groups(pid, body.group_ids)}

    @app.put("/api/people/{pid}/dismissed")
    def person_dismissed(pid: str, body: DismissIn):
        """Hide (or show again) a person without a date of birth in the warnings."""
        return {"dismissed": svc.groups.set_dismissed(pid, body.dismissed)}

    @app.put("/api/people/dismissed")
    def people_dismissed(body: DismissManyIn):
        """Hide (or show again) several people without a date of birth at once."""
        return {"dismissed": svc.groups.set_dismissed_many(body.ids, body.dismissed)}

    # -- calendar ---------------------------------------------------------- #
    @app.get("/api/calendars/{year}")
    def calendar_summary(year: int):
        return svc.summary(year)

    @app.get("/api/albums")
    def albums():
        return {"albums": svc.albums()}

    @app.put("/api/calendars/{year}/options")
    def options(year: int, body: OptionsIn):
        return svc.update_options(year, body.model_dump(exclude_unset=True))

    @app.post("/api/calendars/{year}/generate")
    def generate(year: int, body: GenerateIn | None = None):
        job, started = svc.start_generate(year, fresh=bool(body and body.fresh))
        return JSONResponse(job.to_dict(), status_code=202 if started else 409)

    @app.get("/api/jobs/{job_id}")
    def job(job_id: str):
        j = svc.jobs.get(job_id)
        if not j:
            raise NotFound("No such job")
        return j.to_dict()

    @app.get("/api/calendars/{year}/months/{month}")
    def month(year: int, month: int):
        return svc.month_view(year, month)

    @app.post("/api/calendars/{year}/months/{month}/reshuffle")
    def reshuffle(year: int, month: int):
        return svc.reshuffle(year, month)

    @app.get("/api/calendars/{year}/months/{month}/candidates")
    def candidates(year: int, month: int, person_id: str | None = None):
        return svc.candidates(year, month, person_id)

    @app.post("/api/calendars/{year}/months/{month}/swap")
    def swap(year: int, month: int, body: SwapIn):
        return svc.swap(year, month, body.index, body.asset_id)

    @app.post("/api/calendars/{year}/months/{month}/pin")
    def pin(year: int, month: int, body: PinIn):
        return svc.pin(year, month, body.asset_id, body.pinned)

    @app.post("/api/calendars/{year}/months/{month}/cycle")
    def cycle(year: int, month: int, body: IndexIn):
        """Swap one photo for the next one of the same person / album / favourites."""
        return svc.cycle(year, month, body.index)

    @app.post("/api/calendars/{year}/months/{month}/crop")
    def crop(year: int, month: int, body: CropIn):
        """Frame a photo: focus point x/y in % (0-100) and zoom (1-3). 50/50/1 resets it."""
        return svc.set_crop(year, month, body.asset_id, body.x, body.y, body.zoom)

    @app.post("/api/calendars/{year}/months/{month}/approve")
    def approve(year: int, month: int, body: ApproveIn | None = None):
        return svc.approve(year, month, (body or ApproveIn()).approved)

    @app.post("/api/calendars/{year}/finalize")
    def finalize(year: int, body: FinalizeIn | None = None):
        return svc.finalize(year, (body or FinalizeIn()).finalized)

    # -- AI enhancements --------------------------------------------------- #
    @app.get("/api/ai/providers")
    def ai_providers():
        return {"providers": svc.settings.ai_public(), "catalogue": CATALOGUE}

    @app.put("/api/ai/providers/{name}")
    def save_ai_provider(name: str, body: AIProviderIn):
        return svc.settings.save_ai(name, body.enabled, body.api_key, body.model, body.base_url)

    @app.post("/api/ai/providers/{name}/test")
    def test_ai_provider(name: str):
        return svc.test_ai_provider(name)

    @app.get("/api/calendars/{year}/ai")
    def ai_overview(year: int):
        return svc.ai_overview(year)

    @app.post("/api/calendars/{year}/ai/sets")
    def ai_create_set(year: int, body: AISetIn):
        return svc.create_ai_set(year, body.name, body.prompt, body.provider, body.photos,
                                 body.variants or 2)

    @app.put("/api/calendars/{year}/ai/sets/{set_id}")
    def ai_update_set(year: int, set_id: str, body: AISetIn):
        return svc.update_ai_set(year, set_id, **body.model_dump(exclude_unset=True))

    @app.delete("/api/calendars/{year}/ai/sets/{set_id}")
    def ai_delete_set(year: int, set_id: str):
        svc.delete_ai_set(year, set_id)
        return {"ok": True}

    @app.post("/api/calendars/{year}/ai/sets/{set_id}/generate")
    def ai_generate(year: int, set_id: str):
        job, started = svc.start_ai_generate(year, set_id)
        return JSONResponse(job.to_dict(), status_code=202 if started else 409)

    @app.post("/api/calendars/{year}/ai/choose")
    def ai_choose(year: int, body: AIChooseIn):
        return svc.choose_variant(year, body.asset_id, body.variant_id)

    @app.get("/img/ai/{year}/{vid}")
    def ai_image(year: int, vid: str, size: str = "preview"):
        blob, ctype = svc.ai_variant_image(year, vid, 320 if size == "thumb" else 1440)
        return Response(blob, media_type=ctype, headers={"Cache-Control": "private, max-age=86400"})

    # -- previews ---------------------------------------------------------- #
    @app.get("/calendars/{year}/preview", response_class=HTMLResponse)
    def preview(year: int):
        return svc.preview_html(year)

    @app.get("/calendars/{year}/page/{page}", response_class=HTMLResponse)
    def page(year: int, page: int, bare: bool = False):
        return svc.page_html(year, page, bare)

    @app.get("/img/{kind}/{ident}")
    def image(kind: str, ident: str, v: str | None = None):
        blob, ctype = svc.image(kind, ident, v)
        return Response(blob, media_type=ctype,
                        headers={"Cache-Control": "private, max-age=86400"})

    # -- export ------------------------------------------------------------ #
    @app.post("/api/calendars/{year}/export")
    def export(year: int, body: ExportIn | None = None):
        body = body or ExportIn()
        job, started = svc.start_export(year, pdf=body.pdf, printer=body.printer, fmt=body.format)
        return JSONResponse(job.to_dict(), status_code=202 if started else 409)

    @app.post("/api/calendars/{year}/vistaprint")
    def vistaprint(year: int, body: VistaprintIn | None = None):
        job, started = svc.start_vistaprint(year, (body or VistaprintIn()).format)
        return JSONResponse(job.to_dict(), status_code=202 if started else 409)

    @app.get("/api/exports")
    def exports():
        return svc.exports()

    @app.get("/exports/{name}")
    def download(name: str):
        return FileResponse(svc.export_path(name), filename=name, content_disposition_type="inline")

    from .pages import register_pages
    register_pages(app, svc)
    return app


FONTS_DIR = os.path.join(os.path.dirname(__file__), "static", "fonts")


def load_bundled_fonts(embed=True):
    """@font-face rules for the fonts in immichcal/web/static/fonts.

    embed=True inlines the font files as data URIs (for self-contained exports);
    otherwise they point at /static/fonts/ (for fast in-app previews).
    """
    css_path = os.path.join(FONTS_DIR, "fonts.css")
    if not os.path.exists(css_path):
        return None
    with open(css_path, encoding="utf-8") as f:
        css = f.read()

    def swap(m):
        name = m.group(1)
        if not embed:
            return f"url(/static/fonts/{name})"
        with open(os.path.join(FONTS_DIR, name), "rb") as f:
            return "url(data:font/woff2;base64," + base64.b64encode(f.read()).decode() + ")"

    return re.sub(r"url\(['\"]?([\w.-]+\.woff2)['\"]?\)", swap, css) + "\n"
