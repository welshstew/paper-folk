"""FastAPI application: JSON API, image proxy, previews and exports."""

from __future__ import annotations

import base64
import datetime as dt
import logging
import os
import re

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from pydantic import BaseModel, Field

from .. import __version__
from ..ai.providers import CATALOGUE, AIError
from ..client import AuthError, ImmichError, UnreachableError
from .ai_usage import AllowanceUsed
from .config import Paths
from .jobs import friendly_error
from .service import Busy, NotConfigured, NotFound, Service

log = logging.getLogger("immichcal.web")


# --------------------------------------------------------------------------- bodies
class SettingsIn(BaseModel):
    source: str | None = None
    immich_url: str | None = None
    api_key: str | None = None
    insecure: bool | None = None
    write_birthdays: bool | None = None
    user: str | None = None


class UploadPersonIn(BaseModel):
    name: str | None = Field(None, max_length=80)
    birthday: str | None = Field(None, max_length=10)   # "YYYY-MM-DD" or "--MM-DD"; "" removes it
    hidden: bool | None = None


class UploadFaceIn(BaseModel):
    box: list[float] = Field(min_length=4, max_length=4)
    person: str | None = Field(None, max_length=64)


class UploadPhotoIn(BaseModel):
    faces: list[UploadFaceIn] | None = Field(None, max_length=40)
    favourite: bool | None = None
    taken: str | None = Field(None, max_length=25)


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


class PerpetualIn(BaseModel):
    name: str


class PerpetualOptionsIn(BaseModel):
    name: str | None = None
    show_years: bool | None = None
    cover: bool | None = None
    group: str | None = None
    excluded: list[str] | None = None


class PerpetualPinIn(BaseModel):
    asset: str
    pinned: bool = True


class PerpetualExportIn(BaseModel):
    layout: str = "a4"


class YearsIn(BaseModel):
    name: str
    person: str | None = None


class YearsOptionsIn(BaseModel):
    name: str | None = None
    person: str | None = None
    title: str | None = None
    labels: str | None = None
    missing: str | None = None
    paper: str | None = None
    colour: str | None = None
    from_age: int | None = None
    to_age: int | None = None


class YearsTileIn(BaseModel):
    asset: str | None = None
    pinned: bool | None = None
    crop: dict[str, float] | None = None


class BdayIn(BaseModel):
    person: str
    name: str | None = None


class BdayOptionsIn(BaseModel):
    name: str | None = None
    person: str | None = None
    size: str | None = None
    design: str | None = None
    message: str | None = None
    inside_photo: bool | None = None
    credit: bool | None = None
    colour: str | None = None
    age: int | None = None
    copies: int | None = None


class BdaySlotIn(BaseModel):
    asset: str | None = None
    label: str | None = None
    crop: dict[str, float] | None = None


class BdayExportIn(BaseModel):
    offset_x: float = 0.0
    offset_y: float = 0.0


class YearsExportIn(BaseModel):
    layout: str = "home"
    paper: str | None = None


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


class ComfyTaskIn(BaseModel):
    workflow: str


class ComfyOverrideIn(BaseModel):
    node: str
    input: str
    value: str | int | float | bool | None = None


class ComfyImportIn(BaseModel):
    name: str
    task: str
    workflow: str          # the API-format JSON, as text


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
    stickers: bool = False      # add cut-out face stickers (ComfyUI)


class FillIn(BaseModel):
    assets: list[str] | None = None    # None: every photo that loses 30% or more to the crop


class BackArtIn(BaseModel):
    prompt: str
    preset: str | None = None
    mirror: bool = True        # the same either way up


class SharpenIn(BaseModel):
    variants: list[str] | None = None   # none: every chosen version that prints soft


class DeckIn(BaseModel):
    name: str
    kind: str = "playing"


class DeckNameIn(BaseModel):
    name: str


class DeckOptionsIn(BaseModel):
    size: str | None = None
    face_style: str | None = None
    show_names: bool | None = None
    colour: str | None = None          # Trump Cards
    title_card: bool | None = None
    rules_card: bool | None = None
    codes: bool | None = None
    pair_kind: str | None = None       # Pairs
    pairs: int | None = None
    show_years: bool | None = None
    back_style: str | None = None
    back_colour: str | None = None
    back_title: str | None = None
    back_photo: str | None = None
    back_art: str | None = None


class DeckPeopleIn(BaseModel):
    people: list[str]


class DeckRulesIn(BaseModel):
    rank: dict[str, list[str] | str] | None = None
    suit: dict[str, list[str] | str] | None = None


class DeckCardIn(BaseModel):
    person: str | None = None
    asset: str | None = None
    pinned: bool | None = None
    crop: dict[str, float] | None = None
    # Trump Cards decks only
    title: str | None = None
    fact: str | None = None
    stats: dict[str, float | None] | None = None   # a value locks it; null unlocks it
    good_at: list[str] | None = None
    super: bool | None = None
    year: int | None = None    # Pairs: the year the chosen photo was taken


class BirthdaysIn(BaseModel):
    items: list[dict] = Field(max_length=2000)


class BirthdaySourcesIn(BaseModel):
    carddav: dict | None = None
    ics: dict | None = None


class BirthdayCheckIn(BaseModel):
    source: str = Field(max_length=20)


class ContactsIn(BaseModel):
    filename: str = Field("", max_length=200)
    text: str = Field(max_length=6_000_000)


class TrumpsCategoriesIn(BaseModel):
    categories: list[dict]


class TrumpsAddIn(BaseModel):
    person: str


class TrumpsMoveIn(BaseModel):
    to: int


class DeckAIIn(BaseModel):
    cards: list[str]
    prompt: str
    provider: str
    variants: int = 1
    preset: str | None = None


class DeckAIChooseIn(BaseModel):
    card: str
    variant: str | None = None


class KryptoniteIn(BaseModel):
    card: str | None = None


class DeckExportIn(BaseModel):
    layout: str = "home"        # "home" (sheets) | "printer" (one card per page, 3 mm bleed)
    paper: str = "a4"           # home: "a4" | "letter"
    mode: str = "duplex"        # home: "duplex" | "fronts" | "fold"
    offset_x: float = 0.0       # home duplex: move the backs right (mm)
    offset_y: float = 0.0       # ... and down (mm)
    test_page: bool = True      # home duplex: start with an alignment test sheet


def default_year():
    return dt.date.today().year + 1


# --------------------------------------------------------------------------- app
def create_app(service: Service | None = None) -> FastAPI:
    svc = service or Service(Paths.from_env(), font_css=load_bundled_fonts(embed=True),
                             preview_font_css=load_bundled_fonts(embed=False))
    app = FastAPI(title="Paper Folk", version=__version__,
                  docs_url="/api/docs", openapi_url="/api/openapi.json")
    app.state.service = svc
    # Public mode (PAPER_FOLK_MODE=public): sign-in, and a Service per person. Local: just svc.
    from .accounts import install as install_accounts
    root = svc
    from .spaces import SpaceService

    def make(paths, env, shared, rules, space_id=None):
        cls, extra = (SpaceService, {"space_id": space_id}) if space_id else (Service, {})
        return cls(paths, env, font_css=root.font_css, preview_font_css=root.preview_font_css,
                   timeout=root.timeout, shared=shared, rules=rules, **extra)

    svc = install_accounts(app, root, make, environ=root.settings.env)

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
        if getattr(e, "source", None) == "Uploads":   # Paper Folk's own uploads: not a remote server
            return err(e.status or 400, str(e), "storage_full" if e.status == 413 else "uploads")
        return err(502, str(e), "immich_error")

    @app.exception_handler(AllowanceUsed)
    async def _allowance(_r: Request, e: AllowanceUsed):
        return err(429, str(e), "ai_allowance")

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
        return svc.settings.save(body.immich_url, body.api_key, body.insecure, body.source,
                                 body.write_birthdays, body.user)

    @app.post("/api/settings/test")
    def test_settings(body: SettingsIn):
        """Test the given (unsaved) values, falling back to the saved ones."""
        return svc.test_connection(body.immich_url, body.api_key, body.insecure, body.user)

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

    # -- photos uploaded to Paper Folk ------------------------------------ #
    @app.get("/api/uploads")
    def uploads():
        return svc.uploads_view()

    @app.post("/api/uploads/people", status_code=201)
    def uploads_add_person(body: UploadPersonIn):
        return svc.add_upload_person(body.name or "", body.birthday or None)

    @app.put("/api/uploads/people/{pid}")
    def uploads_person(pid: str, body: UploadPersonIn):
        sent = body.model_dump(exclude_unset=True)
        kw = {"name": sent.get("name"), "hidden": sent.get("hidden")}
        if "birthday" in sent:
            kw["birthday"] = sent["birthday"] or None
        return svc.update_upload_person(pid, **kw)

    @app.delete("/api/uploads/people/{pid}")
    def uploads_delete_person(pid: str):
        return svc.delete_upload_person(pid)

    @app.post("/api/uploads/photos", status_code=201)
    async def uploads_add_photo(request: Request):
        """One photo as the request body (not a form), named by X-Filename."""
        from ..sources.uploads import MAX_FILE
        from urllib.parse import unquote
        if int(request.headers.get("content-length") or 0) > MAX_FILE:
            raise ValueError(f"That photo is over {MAX_FILE // (1024 * 1024)} MB")
        data = bytearray()
        async for chunk in request.stream():
            data += chunk
            if len(data) > MAX_FILE:
                raise ValueError(f"That photo is over {MAX_FILE // (1024 * 1024)} MB")
        name = unquote(request.headers.get("x-filename") or "")
        from starlette.concurrency import run_in_threadpool
        return await run_in_threadpool(svc.add_upload, bytes(data), name)  # Pillow reads it: not on the event loop

    @app.put("/api/uploads/photos/{asset_id}")
    def uploads_photo(asset_id: str, body: UploadPhotoIn):
        faces = None if body.faces is None else [f.model_dump() for f in body.faces]
        return svc.update_upload(asset_id, faces=faces, favourite=body.favourite, taken=body.taken)

    @app.delete("/api/uploads/photos/{asset_id}")
    def uploads_delete_photo(asset_id: str):
        return svc.delete_upload(asset_id)

    # -- birthdays kept in Paper Folk ------------------------------------- #
    @app.get("/api/birthdays")
    def birthdays_list():
        return svc.birthdays_view()

    @app.put("/api/birthdays")
    def birthdays_save(body: BirthdaysIn):
        return svc.set_birthdays(body.items)

    @app.get("/api/birthday-sources")
    def birthday_sources():
        return svc.settings.birthday_sources_public()

    @app.put("/api/birthday-sources")
    def birthday_sources_save(body: BirthdaySourcesIn):
        return svc.settings.save_birthday_sources(body.carddav, body.ics)

    @app.post("/api/birthdays/copy")
    def birthdays_copy():
        """Copy the birthdays kept in Paper Folk to the photo source (Immich, LibrePhotos)."""
        return svc.copy_birthdays()

    @app.post("/api/birthdays/check")
    def birthdays_check(body: BirthdayCheckIn):
        return svc.check_birthday_source(body.source)

    @app.post("/api/birthdays/read")
    def birthdays_read(body: ContactsIn):
        return svc.read_birthdays_file(body.text, body.filename)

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

    # -- perpetual birthday calendars ----------------------------------------- #
    @app.get("/api/perpetual")
    def perpetual_list():
        return svc.list_perpetual()

    @app.post("/api/perpetual")
    def perpetual_create(body: PerpetualIn):
        return JSONResponse(svc.create_perpetual(body.name), status_code=201)

    @app.get("/api/perpetual/{pid}")
    def perpetual(pid: str):
        return svc.perpetual_view(pid)

    @app.put("/api/perpetual/{pid}")
    def perpetual_update(pid: str, body: PerpetualOptionsIn):
        return svc.update_perpetual(pid, body.model_dump(exclude_unset=True))

    @app.delete("/api/perpetual/{pid}")
    def perpetual_delete(pid: str):
        svc.delete_perpetual(pid)
        return {"ok": True}

    @app.get("/api/perpetual/{pid}/people")
    def perpetual_people(pid: str):
        return svc.perpetual_choices(pid)

    @app.post("/api/perpetual/{pid}/generate")
    def perpetual_generate(pid: str, body: GenerateIn | None = None):
        job, started = svc.start_perpetual_generate(pid, fresh=bool(body and body.fresh))
        return JSONResponse(job.to_dict(), status_code=202 if started else 409)

    @app.post("/api/perpetual/{pid}/months/{month}/shuffle")
    def perpetual_shuffle(pid: str, month: int):
        return svc.shuffle_perpetual_month(pid, month)

    @app.put("/api/perpetual/{pid}/months/{month}/pin")
    def perpetual_pin(pid: str, month: int, body: PerpetualPinIn):
        return svc.pin_perpetual_photo(pid, month, body.asset, body.pinned)

    @app.get("/perpetual/{pid}/double", response_class=HTMLResponse)
    def perpetual_double(pid: str, fmt: str = "a4-double"):
        return svc.perpetual_double_html(pid, fmt)

    @app.post("/api/perpetual/{pid}/export")
    def perpetual_export(pid: str, body: PerpetualExportIn | None = None):
        job, started = svc.start_perpetual_export(pid, (body or PerpetualExportIn()).layout)
        return JSONResponse(job.to_dict(), status_code=202 if started else 409)

    @app.get("/perpetual/{pid}/page/{page}", response_class=HTMLResponse)
    def perpetual_page(pid: str, page: int):
        return svc.perpetual_page_html(pid, page)

    @app.get("/perpetual/{pid}/poster", response_class=HTMLResponse)
    def perpetual_poster(pid: str, bare: bool = False):
        return svc.perpetual_poster_html(pid, bare=bare)

    # -- birthday cards ----------------------------------------------------- #
    @app.get("/api/birthdays/upcoming")
    def upcoming(days: int = 60):
        return svc.upcoming_birthdays(max(1, min(days, 366)))

    @app.post("/api/bday")
    def bday_create(body: BdayIn):
        return JSONResponse(svc.create_bday(body.person, body.name), status_code=201)

    @app.get("/api/bday/{pid}")
    def bday(pid: str):
        return svc.bday_view(pid)

    @app.put("/api/bday/{pid}")
    def bday_update(pid: str, body: BdayOptionsIn):
        return svc.update_bday(pid, body.model_dump(exclude_unset=True))

    @app.delete("/api/bday/{pid}")
    def bday_delete(pid: str):
        svc.delete_bday(pid)
        return {"ok": True}

    @app.post("/api/bday/{pid}/generate")
    def bday_generate(pid: str, body: GenerateIn | None = None):
        job, started = svc.start_bday_generate(pid, fresh=bool(body and body.fresh))
        return JSONResponse(job.to_dict(), status_code=202 if started else 409)

    @app.get("/api/bday/{pid}/slots/{slot}/candidates")
    def bday_candidates(pid: str, slot: str):
        return svc.bday_candidates(pid, slot)

    @app.put("/api/bday/{pid}/slots/{slot}")
    def bday_slot(pid: str, slot: str, body: BdaySlotIn):
        return svc.set_bday_slot(pid, slot, body.model_dump(exclude_unset=True))

    @app.post("/api/bday/{pid}/export")
    def bday_export(pid: str, body: BdayExportIn | None = None):
        b = body or BdayExportIn()
        job, started = svc.start_bday_export(pid, (b.offset_x, b.offset_y))
        return JSONResponse(job.to_dict(), status_code=202 if started else 409)

    @app.get("/bday/{pid}/panel/{which}", response_class=HTMLResponse)
    def bday_panel(pid: str, which: str):
        return svc.bday_panel_html(pid, which)

    @app.get("/bday/{pid}/print", response_class=HTMLResponse)
    def bday_print(pid: str):
        return svc.bday_html(pid)

    # -- through the years -------------------------------------------------- #
    @app.post("/api/years")
    def years_create(body: YearsIn):
        return JSONResponse(svc.create_years(body.name, body.person), status_code=201)

    @app.get("/api/years/{pid}")
    def years(pid: str):
        return svc.years_view(pid)

    @app.put("/api/years/{pid}")
    def years_update(pid: str, body: YearsOptionsIn):
        return svc.update_years(pid, body.model_dump(exclude_unset=True))

    @app.delete("/api/years/{pid}")
    def years_delete(pid: str):
        svc.delete_years(pid)
        return {"ok": True}

    @app.post("/api/years/{pid}/generate")
    def years_generate(pid: str, body: GenerateIn | None = None):
        job, started = svc.start_years_generate(pid, fresh=bool(body and body.fresh))
        return JSONResponse(job.to_dict(), status_code=202 if started else 409)

    @app.post("/api/years/{pid}/faces")
    def years_faces(pid: str):
        job, started = svc.start_years_faces(pid)
        return JSONResponse(job.to_dict(), status_code=202 if started else 409)

    @app.get("/api/years/{pid}/ages/{age}/candidates")
    def years_candidates(pid: str, age: int):
        return svc.years_candidates(pid, age)

    @app.put("/api/years/{pid}/ages/{age}")
    def years_tile(pid: str, age: int, body: YearsTileIn):
        return svc.set_years_tile(pid, age, body.model_dump(exclude_unset=True))

    @app.post("/api/years/{pid}/ages/{age}/cycle")
    def years_cycle(pid: str, age: int):
        return svc.cycle_years_tile(pid, age)

    @app.post("/api/years/{pid}/export")
    def years_export(pid: str, body: YearsExportIn | None = None):
        b = body or YearsExportIn()
        job, started = svc.start_years_export(pid, b.layout, b.paper)
        return JSONResponse(job.to_dict(), status_code=202 if started else 409)

    @app.get("/years/{pid}/poster", response_class=HTMLResponse)
    def years_poster(pid: str, bare: bool = False):
        return svc.years_html(pid, bare=bare)

    # -- card decks -------------------------------------------------------- #
    @app.get("/api/decks")
    def decks():
        return svc.list_decks()

    @app.post("/api/decks")
    def create_deck(body: DeckIn):
        d = svc.decks.create(body.name, body.kind)
        return JSONResponse(svc.deck_view(d["id"]), status_code=201)

    @app.get("/api/decks/{deck_id}")
    def deck(deck_id: str):
        return svc.deck_view(deck_id)

    @app.put("/api/decks/{deck_id}/name")
    def rename_deck(deck_id: str, body: DeckNameIn):
        return svc.rename_deck(deck_id, body.name)

    @app.delete("/api/decks/{deck_id}")
    def delete_deck(deck_id: str):
        svc.delete_deck(deck_id)
        return {"ok": True}

    @app.put("/api/decks/{deck_id}/options")
    def deck_options(deck_id: str, body: DeckOptionsIn):
        return svc.update_deck_options(deck_id, body.model_dump(exclude_unset=True))

    @app.put("/api/decks/{deck_id}/people")
    def deck_people(deck_id: str, body: DeckPeopleIn):
        return svc.set_deck_people(deck_id, body.people)

    @app.put("/api/decks/{deck_id}/rules")
    def deck_rules(deck_id: str, body: DeckRulesIn):
        return svc.set_deck_rules(deck_id, body.rank, body.suit)

    @app.put("/api/decks/{deck_id}/cards/{cid}")
    def deck_card(deck_id: str, cid: str, body: DeckCardIn):
        return svc.set_deck_card(deck_id, cid, body.model_dump(exclude_unset=True))

    @app.post("/api/decks/{deck_id}/cards/{cid}/cycle")
    def deck_card_cycle(deck_id: str, cid: str):
        return svc.cycle_deck_card(deck_id, cid)

    @app.get("/api/decks/{deck_id}/cards/{cid}/candidates")
    def deck_card_candidates(deck_id: str, cid: str, person_id: str | None = None):
        return svc.deck_candidates(deck_id, cid, person_id)

    @app.put("/api/decks/{deck_id}/categories")
    def trumps_categories(deck_id: str, body: TrumpsCategoriesIn):
        return svc.set_trumps_categories(deck_id, body.categories)

    @app.post("/api/decks/{deck_id}/rebalance")
    def trumps_rebalance(deck_id: str):
        return svc.rebalance_trumps(deck_id)

    @app.post("/api/decks/{deck_id}/cards")
    def trumps_add(deck_id: str, body: TrumpsAddIn):
        if svc.decks.load(deck_id)["kind"] == "pairs":
            return svc.add_pairs_pair(deck_id, body.person)
        return svc.add_trumps_card(deck_id, body.person)

    @app.delete("/api/decks/{deck_id}/cards/{cid}")
    def trumps_delete(deck_id: str, cid: str):
        if svc.decks.load(deck_id)["kind"] == "pairs":
            return svc.delete_pairs_pair(deck_id, cid)
        return svc.delete_trumps_card(deck_id, cid)

    @app.put("/api/decks/{deck_id}/cards/{cid}/place")
    def trumps_move(deck_id: str, cid: str, body: TrumpsMoveIn):
        return svc.move_trumps_card(deck_id, cid, body.to)

    @app.put("/api/decks/{deck_id}/kryptonite")
    def trumps_kryptonite(deck_id: str, body: KryptoniteIn):
        return svc.set_kryptonite(deck_id, body.card)

    @app.post("/api/decks/{deck_id}/generate")
    def deck_generate(deck_id: str, body: GenerateIn | None = None):
        job, started = svc.start_deck_generate(deck_id, fresh=bool(body and body.fresh))
        return JSONResponse(job.to_dict(), status_code=202 if started else 409)

    @app.post("/api/decks/{deck_id}/export")
    def deck_export(deck_id: str, body: DeckExportIn | None = None):
        b = body or DeckExportIn()
        job, started = svc.start_deck_export(deck_id, b.layout, b.paper, b.mode,
                                             (b.offset_x, b.offset_y), b.test_page)
        return JSONResponse(job.to_dict(), status_code=202 if started else 409)

    @app.post("/api/decks/{deck_id}/ai")
    def deck_ai(deck_id: str, body: DeckAIIn):
        job, started = svc.start_deck_ai(deck_id, body.cards, body.prompt, body.provider,
                                         body.variants, body.preset)
        return JSONResponse(job.to_dict(), status_code=202 if started else 409)

    @app.post("/api/decks/{deck_id}/back-art")
    def deck_back_art(deck_id: str, body: BackArtIn):
        job, started = svc.start_back_art(deck_id, body.prompt, body.preset, body.mirror)
        return JSONResponse(job.to_dict(), status_code=202 if started else 409)

    @app.put("/api/decks/{deck_id}/ai/choose")
    def deck_ai_choose(deck_id: str, body: DeckAIChooseIn):
        return svc.choose_deck_variant(deck_id, body.card, body.variant)

    @app.delete("/api/decks/{deck_id}/ai/{vid}")
    def deck_ai_delete(deck_id: str, vid: str):
        return svc.delete_deck_variant(deck_id, vid)

    @app.get("/img/deck-ai/{deck_id}/{vid}")
    def deck_ai_image(deck_id: str, vid: str, size: str = "preview"):
        blob, ctype = svc.deck_variant_image(deck_id, vid, 320 if size == "thumb" else 1440)
        return Response(blob, media_type=ctype, headers={"Cache-Control": "private, max-age=86400"})

    @app.post("/api/bday/{pid}/ai")
    def bday_ai(pid: str, body: DeckAIIn):
        job, started = svc.start_deck_ai(pid, body.cards, body.prompt, body.provider,
                                         body.variants, body.preset, scope="bday")
        return JSONResponse(job.to_dict(), status_code=202 if started else 409)

    @app.put("/api/bday/{pid}/ai/choose")
    def bday_ai_choose(pid: str, body: DeckAIChooseIn):
        return svc.choose_deck_variant(pid, body.card, body.variant, scope="bday")

    @app.delete("/api/bday/{pid}/ai/{vid}")
    def bday_ai_delete(pid: str, vid: str):
        return svc.delete_deck_variant(pid, vid, scope="bday")

    @app.get("/img/bday-ai/{pid}/{vid}")
    def bday_ai_image(pid: str, vid: str, size: str = "preview"):
        blob, ctype = svc.deck_variant_image(pid, vid, 320 if size == "thumb" else 1440, scope="bday")
        return Response(blob, media_type=ctype, headers={"Cache-Control": "private, max-age=86400"})

    @app.get("/decks/{deck_id}/card/{cid}", response_class=HTMLResponse)
    def deck_card_page(deck_id: str, cid: str):
        return svc.deck_card_html(deck_id, cid)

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

    # -- ComfyUI workflows ------------------------------------------------- #
    @app.get("/api/comfyui/workflows")
    def comfy_workflows(refresh: bool = False):
        return svc.comfy_status(force=refresh)

    @app.put("/api/comfyui/tasks/{task}")
    def comfy_task(task: str, body: ComfyTaskIn):
        return svc.set_comfy_task(task, body.workflow)

    @app.put("/api/comfyui/workflows/{wid}/settings")
    def comfy_override(wid: str, body: ComfyOverrideIn):
        return svc.set_comfy_override(wid, body.node, body.input, body.value)

    @app.post("/api/comfyui/workflows")
    def comfy_import(body: ComfyImportIn):
        return svc.import_comfy_workflow(body.name, body.task, body.workflow)

    @app.delete("/api/comfyui/workflows/{wid}")
    def comfy_delete(wid: str):
        return svc.delete_comfy_workflow(wid)

    @app.get("/api/comfyui/workflows/{wid}.json")
    def comfy_download(wid: str):
        wf = svc.comfy_workflow_json(wid)
        safe = re.sub(r"[^\w.-]+", "-", wf.name).strip("-") or wf.id
        return JSONResponse(wf.graph, headers={
            "Content-Disposition": f'attachment; filename="paper-folk-{safe}.json"'})

    @app.get("/api/calendars/{year}/ai")
    def ai_overview(year: int):
        return svc.ai_overview(year)

    @app.get("/api/calendars/{year}/print-check")
    def print_check(year: int):
        return svc.print_check(year)

    @app.post("/api/calendars/{year}/ai/sharpen")
    def ai_sharpen(year: int, body: SharpenIn | None = None):
        job, started = svc.start_sharpen(year, (body or SharpenIn()).variants)
        return JSONResponse(job.to_dict(), status_code=202 if started else 409)

    @app.post("/api/calendars/{year}/ai/fill")
    def ai_fill(year: int, body: FillIn | None = None):
        job, started = svc.start_fill(year, (body or FillIn()).assets)
        return JSONResponse(job.to_dict(), status_code=202 if started else 409)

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
        body = body or VistaprintIn()
        job, started = svc.start_vistaprint(year, body.format, body.stickers)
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
