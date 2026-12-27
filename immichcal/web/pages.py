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
from ..ai.key_help import KEY_HELP
from ..ai.providers import CATALOGUE
from ..render import ACCENTS, crop_style
from ..builder import FILLERS
from ..cards import deck as D
from ..cards.impose import MODES
from ..cards.sizes import CARD_SIZES, PAPERS
from ..render_double import FORMATS
from .accounts import current_user, safe_next
from .spaces import current_space
from .auth import COOKIE, SOURCES_FOR_USERS
from .oidc import PROVIDERS
from .jobs import friendly_error
from .service import NotConfigured, check_month, check_year

HERE = os.path.dirname(__file__)
SUIT_SYMBOLS = {"S": "♠", "H": "♥", "D": "♦", "C": "♣"}
FORMAT_CHOICES = {"a4": "A4 portrait (one page per month)",
                  **{k: f"{v[0]} – Vistaprint-style" for k, v in FORMATS.items()}}

DECK_MODES = {"duplex": "double-sided", "fronts": "fronts only", "fold": "fold and glue"}


SIZE_WORDS = {"trump": "Trumps 62 × 100 mm", "square": "square 63.5 mm"}


def deck_export_label(kind):
    """'home-a4-duplex' -> 'Home print, A4, double-sided'; 'printer-poker' -> 'Printer PDF, poker'."""
    parts = kind.split("-")
    if parts[0] == "home" and len(parts) == 3:
        return f"Home print, {PAPERS.get(parts[1], (parts[1],))[0]}, {DECK_MODES.get(parts[2], parts[2])}"
    if parts[0] == "printer" and len(parts) == 2:
        return f"Printer PDF, {SIZE_WORDS.get(parts[1], parts[1])}"
    if parts[0] == "leaflet":
        return "Rules leaflet, A4"
    if parts[0] == "images" and len(parts) == 2:
        return f"Card images (ZIP), {SIZE_WORDS.get(parts[1], parts[1])}"
    if parts[0] == "stats":
        return "Stats (CSV)"
    return kind


def register_pages(app, svc):
    templates = Jinja2Templates(directory=os.path.join(HERE, "templates"))
    templates.env.globals.update(version=__version__, MONTHS=MONTHS, ACCENTS=ACCENTS,
                                 this_month=lambda: dt.date.today().month,
                                 crop_css=lambda c: crop_style(c["x"], c["y"], c["zoom"]) if c else "")
    app.mount("/static", StaticFiles(directory=os.path.join(HERE, "static")), name="static")

    def next_year():
        return dt.date.today().year + 1

    def frame(fmt):
        """CSS px size of one preview 'page' (double formats show photo + days stacked)."""
        return (1123, 1587) if fmt in FORMATS else (794, 1123)

    def configured(s):
        """The photo source has what it needs: an address, and a key or user if it takes one."""
        return bool(s["immich_url"] and (s["has_key"] or not s["needs_key"]) and (s["user"] or not s["needs_user"]))

    def page(request, name, active, year=None, **ctx):
        s = svc.settings.public()
        space = current_space()
        nav = {"configured": configured(s), "src": s["source_phrase"], "src_kind": s["source"],
               "write_back": s["write_birthdays"]}
        if space:   # a space always keeps its own photos, even on pages that are the person's own
            nav = {"configured": True, "src": "the space's photos", "src_kind": "uploads", "write_back": False}
        me = current_user()
        services = getattr(app.state, "services", None)   # public mode only
        mine = services.spaces.of(me["id"]) if me and services else []
        unread = {sid: services.activity(sid).unread(me["id"]) for sid, _sp, _r in mine} if mine else {}
        live = {"seq": services.activity(space["id"]).seq(), "unread": unread.get(space["id"], 0)} if space else None
        return templates.TemplateResponse(request, name, {
            "live": live, "unread": unread,
            "elsewhere": sum(n for k, n in unread.items() if not space or k != space["id"]),
            "active": active, "year": year or next_year(), **nav,
            "me": me, "public": public, "support": support_url(), "space": space,
            "my_spaces": mine, **ctx})

    def support_url():
        """Public mode only: the admin's Buy Me a Coffee (or similar) page, or None."""
        if not public:
            return None
        env = (svc.settings.env.get("SUPPORT_URL") if not svc.settings.shared else
               svc.settings.shared.env.get("SUPPORT_URL")) or ""
        url = env.strip() or app.state.auth.policy().get("support_url") or ""
        return url if url.startswith("https://") else None

    public = getattr(app.state, "mode", "local") == "public"

    def signin(request, kind, **ctx):
        """The sign-in, first-admin and invite pages: no nav, and nothing of anyone's data."""
        return templates.TemplateResponse(request, "signin.html", {"kind": kind, "year": next_year(),
                                                                   "support": support_url(), **ctx})

    if public:
        auth = app.state.auth

        @app.get("/login", response_class=HTMLResponse, include_in_schema=False)
        def login_page(request: Request, next: str = "/", error: str = ""):
            if auth.session_user(request.cookies.get(COOKIE))[0]:
                return RedirectResponse(safe_next(next), status_code=303)
            if not auth.has_admin():
                return signin(request, "no-admin")
            return signin(request, "login", next=safe_next(next), providers=app.state.oidc.ready(),
                          error=app.state.signin_error(error))

        @app.get("/setup", response_class=HTMLResponse, include_in_schema=False)
        def setup_page(request: Request, token: str = ""):
            if not auth.setup_ok(token):
                return RedirectResponse("/login", status_code=303)
            return signin(request, "setup", token=token)

        @app.get("/invite/{token}", response_class=HTMLResponse, include_in_schema=False)
        def invite_page(request: Request, token: str):
            uid, u = auth.invited(token)
            if not uid:
                return signin(request, "expired")
            return signin(request, "invite", token=token, name=u["name"], email=u["email"],
                          reset=bool(u.get("password")), providers=app.state.oidc.ready())

        @app.get("/spaces", response_class=HTMLResponse, include_in_schema=False)
        def spaces_page(request: Request):
            return page(request, "spaces.html", "settings")

        @app.get("/admin", response_class=HTMLResponse, include_in_schema=False)
        def admin_page(request: Request):
            return page(request, "admin.html", "settings", sources={k: v["label"] for k, v in
                        svc.settings.SOURCES.items() if k in SOURCES_FOR_USERS})

    def immich_error(e):
        if isinstance(e, NotConfigured):
            return str(e)
        return friendly_error(e)

    @app.get("/", response_class=HTMLResponse, include_in_schema=False)
    def home(request: Request):
        """"What would you like to print?": a tile for each printable and recent projects."""
        s = svc.settings.public()
        if not configured(s):
            return RedirectResponse("/settings", status_code=303)
        people, everyone, upcoming = [], [], []
        try:
            everyone, upcoming = svc.bday_people(), svc.upcoming_birthdays()
            people = [p for p in everyone if p["born"]]
        except (ImmichError, NotConfigured):
            pass
        return page(request, "home.html", "home", calendars=svc.recent_calendars(),
                    decks=svc.list_decks(), perpetual=svc.list_perpetual(),
                    years=svc.list_years(), bday=svc.list_bday(), people=people,
                    everyone=everyone, upcoming=upcoming)

    @app.get("/bday/{pid}", response_class=HTMLResponse, include_in_schema=False)
    def bday_page(request: Request, pid: str):
        try:
            v = svc.bday_view(pid)
        except KeyError:
            return RedirectResponse("/", status_code=303)
        everyone, error = [], None
        try:
            everyone = svc.bday_people()
        except (ImmichError, NotConfigured) as e:
            error = immich_error(e)
        return page(request, "bday.html", "home", v=v, error=error, everyone=everyone)

    @app.get("/years/{pid}", response_class=HTMLResponse, include_in_schema=False)
    def years_page(request: Request, pid: str):
        try:
            v = svc.years_view(pid)
        except KeyError:
            return RedirectResponse("/", status_code=303)
        people, error = [], None
        try:
            people = svc.years_people()
        except (ImmichError, NotConfigured) as e:
            error = immich_error(e)
        from ..render_years import PAPER_COLOURS
        return page(request, "years.html", "home", v=v, error=error, people=people,
                    colours=PAPER_COLOURS)

    @app.get("/perpetual/{pid}", response_class=HTMLResponse, include_in_schema=False)
    def perpetual_page(request: Request, pid: str):
        try:
            v = svc.perpetual_view(pid)
        except KeyError:
            return RedirectResponse("/", status_code=303)
        choices, error = {"people": [], "groups": [], "missing": 0}, None
        try:
            choices = svc.perpetual_choices(pid)
        except (ImmichError, NotConfigured) as e:
            error = immich_error(e)
        return page(request, "perpetual.html", "home", v=v, error=error, **choices)

    @app.get("/settings", response_class=HTMLResponse, include_in_schema=False)
    def settings_page(request: Request):
        me, links, has_password = current_user(), [], True
        if me:
            u = app.state.auth.user(me["id"]) or {}
            has_password = bool(u.get("password"))
            links = [(n, app.state.oidc.config(n)["name"]) for n in sorted(u.get("links") or {}) if n in PROVIDERS]
        return page(request, "settings.html", "settings", settings=svc.settings.public(),
                    ai=svc.settings.ai_public(), catalogue=CATALOGUE, links=links, has_password=has_password,
                    ai_usage=svc.ai_usage(), key_help=KEY_HELP)

    @app.get("/photos", response_class=HTMLResponse, include_in_schema=False)
    def photos_page(request: Request):
        """People and photos uploaded to Paper Folk (Photo source: Upload to Paper Folk)."""
        if svc.settings.source_kind() != "uploads":
            return RedirectResponse("/settings", status_code=303)
        v, error = None, None
        try:
            v = svc.uploads_view()
        except (ImmichError, NotConfigured) as e:
            error = immich_error(e)
        return page(request, "photos.html", "photos", v=v, error=error, today=dt.date.today().isoformat())

    @app.get("/birthdays", response_class=HTMLResponse, include_in_schema=False)
    def birthdays_page(request: Request):
        v, error = {"people": [], "source": "Immich"}, None
        try:
            v = svc.birthdays_view()
        except (ImmichError, NotConfigured) as e:
            error = immich_error(e)
        return page(request, "birthdays.html", "people", v=v, error=error,
                    src=svc.settings.birthday_sources_public())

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

    # -- card decks -------------------------------------------------------- #
    @app.get("/cards", response_class=HTMLResponse, include_in_schema=False)
    def cards_page(request: Request):
        frames = {k: (round(s.w * 96 / 25.4), round(s.h * 96 / 25.4)) for k, s in CARD_SIZES.items()}
        return page(request, "cards.html", "cards", decks=svc.list_decks(), frames=frames,
                    sizes={k: v.label for k, v in CARD_SIZES.items()})

    @app.get("/cards/{deck_id}", response_class=HTMLResponse, include_in_schema=False)
    def deck_page(request: Request, deck_id: str):
        try:
            v = svc.deck_view(deck_id)
        except KeyError:
            return RedirectResponse("/cards", status_code=303)
        choices, error = {"people": [], "groups": []}, None
        try:
            choices = svc.deck_people_choices()
        except (ImmichError, NotConfigured) as e:
            error = immich_error(e)
        size = CARD_SIZES[v["options"]["size"]]
        px = 96 / 25.4
        in_deck = set(v["people"])
        if v["kind"] == "pairs":
            per_person = {}
            for p in v["pairs"]:
                per_person[p["person"]] = per_person.get(p["person"], 0) + 1
            return page(request, "pairs.html", "cards", v=v, error=error,
                        people=choices["people"], groups=choices["groups"],
                        picked=[p for p in choices["people"] if p["id"] in in_deck],
                        per_person=per_person,
                        card_w=round(size.w * px), card_h=round(size.h * px),
                        papers={k: p[0] for k, p in PAPERS.items()}, modes=MODES,
                        export_label=deck_export_label)
        if v["kind"] == "trumps":
            per_person = {}
            for c in v["cards"]:
                per_person[c["person"]] = per_person.get(c["person"], 0) + 1
            return page(request, "trumps.html", "cards", v=v, error=error,
                        people=choices["people"], groups=choices["groups"],
                        picked=[p for p in choices["people"] if p["id"] in in_deck],
                        per_person=per_person,
                        card_w=round(size.w * px), card_h=round(size.h * px),
                        papers={k: p[0] for k, p in PAPERS.items()}, modes=MODES,
                        export_label=deck_export_label)
        return page(request, "deck.html", "cards", v=v, error=error,
                    people=choices["people"], groups=choices["groups"],
                    picked=[p for p in choices["people"] if p["id"] in in_deck],
                    suits=[(s, D.SUIT_NAMES[s], v["cards"][i * 13:(i + 1) * 13])
                           for i, s in enumerate(D.SUITS)],
                    jokers=v["cards"][52:], ranks=D.RANKS, rank_names=D.RANK_NAMES,
                    suit_names=D.SUIT_NAMES, symbols=SUIT_SYMBOLS,
                    card_w=round(size.w * px), card_h=round(size.h * px),
                    papers={k: p[0] for k, p in PAPERS.items()}, modes=MODES,
                    export_label=deck_export_label)

    @app.get("/exports", response_class=HTMLResponse, include_in_schema=False)
    def exports_page(request: Request, year: int | None = None):
        year = check_year(year or next_year())
        summary = svc.summary(year)
        soft = svc.print_check(year) if summary["generated_at"] else None
        return page(request, "exports.html", "exports", year=year, s=summary, soft=soft,
                    stickers_ready=svc.comfy_ready("cutout"), exports=svc.exports(), formats=FORMAT_CHOICES)
