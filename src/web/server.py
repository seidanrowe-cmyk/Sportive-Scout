"""Routes of the Sportive Scout website.

    create_app() -> Flask app          python app.py  starts it for a coach

Pages
    /                    what Sportive Scout is (first visit), or your films
    /films               your films and the matchup
    /films/new           add a film        /films/<id>   one film: analyze, check, fix
    /films/<id>/moments  watch and mark goals, shots and set pieces
    /report/...          summary, the game, both teams, game plan, PDF
    /report/ask          ask anything about the two teams
    /sample/...          the same report with made-up teams
    /settings            the optional Claude key

The app runs on the coach's own computer and answers only to it: requests must be
addressed to localhost, and other websites can't send it commands (see _only_this_site).
"""
import io
import os
import re
import threading
import zlib
from pathlib import Path
from urllib.parse import urlsplit

from flask import (Flask, abort, jsonify, redirect, render_template, request,
                   send_file, url_for)

from src import (auto_analysis, config, coach_pdf, drive_link, extract, file_picker, games_store,
                 jobs as jobs_module, local_videos, moments, sample_data, video_check)
from src.aggregate import has_report, same_team, team_profile
from src.analyzer import load_log, log_path
from src.ask import agent
from src.ask.chat import Chats
from src.ask.facts import Facts
from src.visualize import slugify
from src.web import ask_view, film as film_module, forms, pitch_svg, report_view

UPLOAD_LIMIT = 1024 ** 3
STATIC = Path(__file__).parent / "static"
_pdf_lock = threading.Lock()                 # matplotlib draws one thing at a time


def create_app(jobs=None, chats=None):
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = UPLOAD_LIMIT
    app.jobs = jobs or jobs_module.Jobs()
    app.downloads = jobs_module.Jobs(_download_work)
    app.chats = chats or Chats(lambda: config.CHATS_DIR)
    app.checked = {}                          # (path, size, mtime) -> video_check result
    _safety(app)
    _pages(app)
    _report_pages(app)
    _api(app)
    return app


# ---------- safety: only this computer, only this site ----------

LOCAL_HOSTS = {"localhost", "127.0.0.1", "[::1]"}


def _host_allowed(host):
    name = host.rsplit(":", 1)[0] if not host.endswith("]") else host
    return name in LOCAL_HOSTS or (os.environ.get("CODESPACES") == "true"
                                   and name.endswith(".app.github.dev"))


def _safety(app):
    @app.before_request
    def _only_this_site():
        if not _host_allowed(request.host):
            abort(403)
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            site = request.headers.get("Sec-Fetch-Site")
            origin = request.headers.get("Origin")
            if site not in (None, "same-origin", "none"):
                abort(403)
            if origin and not _host_allowed(urlsplit(origin).netloc):
                abort(403)

    @app.after_request
    def _headers(response):
        response.headers.setdefault("Content-Security-Policy",
                                    "default-src 'self'; style-src 'self' 'unsafe-inline'; "
                                    "img-src 'self' data:; frame-ancestors 'self'; "
                                    "base-uri 'none'; form-action 'self'")
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        return response

    @app.context_processor
    def _everywhere():
        return {"version": config.APP_VERSION, "section": request.path.split("/")[1],
                "secs": lambda text: forms.seconds(text) or 0}

    @app.template_filter("basename")
    def _basename(path):
        return re.split(r"[\\/]", str(path or ""))[-1]

    def _error(err):
        code = getattr(err, "code", 500)
        text = {404: ("That page isn't here", "The film or page may have been deleted."),
                413: ("That clip is too big to upload",
                      "Uploads are for clips up to 1 GB. Pick a full game from this computer "
                      "instead: it's read where it is, with no waiting."),
                403: ("That's not allowed", "Open Sportive Scout from its own window.")}.get(
            code, ("Something broke", "Go back and try again. The black window has the details."))
        if request.path.startswith("/api/"):
            return jsonify(problem=f"{text[0]}. {text[1]}"), code
        return render_template("message.html", title=text[0], text=text[1]), code
    for code in (403, 404, 413, 500):
        app.register_error_handler(code, _error)


# ---------- data ----------

def load():
    """games.yaml, without the shipped examples."""
    cfg = (config.load_config(config.GAMES_FILE) if config.GAMES_FILE.exists()
           else {"matchup": {}, "games": []})
    cfg["games"] = games_store.real_games(cfg)
    m = cfg["matchup"]
    cfg["matchup"] = {k: "" if m.get(k) in games_store.TEMPLATE_TEAMS else (m.get(k) or "")
                      for k in ("our_team", "opponent")}
    return cfg


def find_game(cfg, game_id):
    game = next((g for g in cfg["games"] if g["id"] == game_id), None)
    return game or abort(404)


_profiles = {}


def profiles(source):
    """(us, them) for the report or the sample. Worked out again only when a log or
    games.yaml changed."""
    if source == "sample":
        sample_data.ensure()
        cfg, logs = config.load_config(config.SAMPLE_GAMES_FILE), config.SAMPLE_LOGS_DIR
    else:
        cfg, logs = load(), config.LOGS_DIR
    names = cfg["matchup"]["our_team"], cfg["matchup"]["opponent"]
    stamp = (names, repr(cfg["games"]), tuple(
        (g["id"], log_path(g["id"], logs).stat().st_mtime_ns)
        for g in cfg["games"] if log_path(g["id"], logs).exists()))
    if _profiles.get(source, (None,))[0] != stamp:
        _profiles[source] = (stamp, tuple(team_profile(cfg, n, logs) for n in names))
    return _profiles[source][1]


def game_state(app, game):
    """Where one film stands, in words and for the progress bar."""
    job = app.jobs.state(game["id"])
    summary = auto_analysis.load_summary(game["id"])
    watched = len(auto_analysis.load_observations(game["id"])) if not summary else 0
    exists = config.video_path(game).exists()
    if job and job["status"] in jobs_module.ACTIVE:
        status = job["status"]
    elif job and job["status"] == "failed":
        status = "failed"
    elif summary or log_path(game["id"]).exists():
        status = "quick" if summary and summary.get("minutes") else "done"
    elif watched:
        status = "paused"
    else:
        status = "new"
    return {"status": status, "job": job, "summary": summary, "watched": watched,
            "film_found": exists, "label": STATUS_WORDS[status]}


def likely_goals(game):
    """Goals found on film that nobody has checked yet."""
    return moments.unchecked_goals(game, load_log(game["id"]))


STATUS_WORDS = {"waiting": "Waiting", "running": "Watching", "stopping": "Stopping",
                "failed": "Needs a look", "quick": "First 5 minutes only", "done": "Report ready",
                "paused": "Stopped partway", "new": "Not watched yet"}


def api_key():
    return (games_store.load_local_setting("anthropic_api_key", config.LOCAL_SETTINGS_FILE)
            or os.environ.get("ANTHROPIC_API_KEY"))


# ---------- pages ----------

def _pages(app):
    @app.get("/")
    def home():
        if load()["games"]:
            return redirect(url_for("films"))
        return about()

    @app.get("/about")
    def about():
        us, them = profiles("sample")
        return render_template("home.html", **report_view.home(us, them))

    @app.get("/films")
    def films():
        cfg = load()
        teams = games_store.team_names(cfg["games"])
        ready = {t: has_report(cfg, t) for t in teams}
        cards = [(g, game_state(app, g)) for g in reversed(cfg["games"])]
        return render_template("films.html", cards=cards, matchup=cfg["matchup"], teams=teams,
                               ready=ready, format_time=config.format_time)

    @app.post("/matchup")
    def matchup():
        cfg = load()
        teams = games_store.team_names(cfg["games"])
        ours, opponent = request.form.get("our_team"), request.form.get("opponent")
        if ours in teams and opponent in teams and not same_team(ours, opponent):
            games_store.set_matchup(ours, opponent, config.GAMES_FILE)
            return redirect(url_for("report", source="report"))
        return redirect(url_for("films", matchup="same") + "#matchup")

    @app.route("/films/new", methods=["GET", "POST"])
    def new_film():
        cfg = load()
        if request.method == "GET":
            return _form_page(cfg, forms.blank(cfg["matchup"]["our_team"]), {})
        values = forms.read(request.form)
        found, length = _form_problems(app, values)
        if found:
            return _form_page(cfg, values, found, length), 422
        entry = forms.new_entry(values, {g["id"] for g in cfg["games"]})
        games_store.add_game(entry, config.GAMES_FILE)
        app.jobs.start(entry["id"], **_run_options(request.form))
        return redirect(url_for("film", game_id=entry["id"]))

    @app.route("/films/<game_id>/edit", methods=["GET", "POST"])
    def edit_film(game_id):
        cfg = load()
        game = find_game(cfg, game_id)
        if request.method == "GET":
            return _form_page(cfg, forms.from_game(game), {}, game=game)
        values = forms.read(request.form)
        found, length = _form_problems(app, values)
        if app.jobs.active(game_id):
            found["file"] = "This film is being watched right now. Stop it first, then change it."
        if found:
            return _form_page(cfg, values, found, length, game), 422
        games_store.update_game(game_id, forms.to_fields(values, game), config.GAMES_FILE)
        app.jobs.forget(game_id)
        problem = _rebuild(game_id)
        return redirect(url_for("film", game_id=game_id, saved="problem" if problem else "yes"))

    @app.get("/films/<game_id>")
    def film(game_id):
        cfg = load()
        game = find_game(cfg, game_id)
        check = auto_analysis.tracking_dir(game_id) / "team_check.jpg"
        m, likely = cfg["matchup"], likely_goals(game)
        in_matchup = all(any(same_team(t, n) for n in m.values())
                         for t in (game["analyzed_team_name"], game["other_team_name"]))
        return render_template(
            "film.html", likely=len(likely), total=moments.score(game),
            off=moments.against_score(game, game["goal_times"] + likely), marked=len(moments.marked(game)), game=game, state=game_state(app, game), in_matchup=in_matchup,
            shirts=(forms.shirt(game["kit_colors"].get("analyzed_team")),
                    forms.shirt(game["kit_colors"].get("other_team"))),
            swatch=dict(forms.SWATCHES), key=bool(api_key()),
            costs=_claude_costs(),
            check=int(check.stat().st_mtime) if check.exists() else None,
            format_time=config.format_time, saved=request.args.get("saved"))

    @app.route("/films/<game_id>/moments", methods=["GET", "POST"])
    def mark(game_id):
        game = find_game(load(), game_id)
        problem, values = None, {"team": "", "time": "", "type": "goal"}
        if request.method == "POST":
            fields, problem = forms.mark(request.form, game)
            if not problem:
                games_store.update_game(game_id, fields, config.GAMES_FILE)
                return redirect(url_for("mark", game_id=game_id))
            values.update({k: request.form.get(k, "") for k in values})
        likely = likely_goals(game)
        log = load_log(game_id)
        stretches = moments.near_goal(log)
        return render_template(
            "mark.html", game=game, problem=problem, v=values, likely=likely, maybe=moments.maybe_goals(game, log), clock=config.format_time,
            total=moments.score(game), off=moments.against_score(game, game["goal_times"] + likely),
            stretches=stretches, watch_minutes=round(moments.minutes_of(stretches)),
            set_pieces=sum(s["set_piece"] for s in stretches),
            play_minutes=round(sum(e.get("covers_seconds") or 0 for e in log if e.get("half")) / 60),
            names={"analyzed_team": game["analyzed_team_name"], "other_team": game["other_team_name"]},
            marked=moments.marked(game), types=moments.TYPES, outcomes=moments.OUTCOMES,
            how=moments.HOW, sides=moments.SIDES, pitch=pitch_svg.blank(),
            start=int(game["kickoff_s"] or 0), film_found=config.video_path(game).is_file(),
            ), 422 if problem else 200

    @app.post("/films/<game_id>/start")
    def start(game_id):
        find_game(load(), game_id)
        app.jobs.start(game_id, **_run_options(request.form))
        return redirect(url_for("film", game_id=game_id))

    @app.post("/films/<game_id>/stop")
    def stop(game_id):
        app.jobs.stop(game_id)
        return redirect(url_for("film", game_id=game_id))

    @app.post("/films/<game_id>/swap")
    def swap(game_id):
        """ "The teams are swapped": trade the two shirt colors and redo the report."""
        game = find_game(load(), game_id)
        if not app.jobs.active(game_id):
            kits = game["kit_colors"]
            games_store.update_game(game_id, {"kit_colors": {
                "analyzed_team": kits.get("other_team", ""),
                "other_team": kits.get("analyzed_team", "")}}, config.GAMES_FILE)
            _rebuild(game_id)
        return redirect(url_for("film", game_id=game_id, saved="yes") + "#check")

    @app.post("/films/<game_id>/delete")
    def delete(game_id):
        find_game(load(), game_id)
        if app.jobs.active(game_id):
            app.jobs.stop(game_id)
            return redirect(url_for("film", game_id=game_id))
        games_store.delete_game(game_id, config.GAMES_FILE)
        app.jobs.forget(game_id)
        return redirect(url_for("films"))

    @app.get("/films/<game_id>/video")
    def video(game_id):
        path = config.video_path(find_game(load(), game_id))
        return film_module.send_video(path) if path.is_file() else abort(404)

    @app.get("/films/<game_id>/still")
    def still(game_id):
        path = config.video_path(find_game(load(), game_id))
        if not path.is_file():
            abort(404)
        return film_module.send_still(path, request.args.get("t", 0.0, type=float))

    @app.get("/films/<game_id>/check.jpg")
    def check_picture(game_id):
        find_game(load(), game_id)
        path = auto_analysis.tracking_dir(game_id) / "team_check.jpg"
        return send_file(path) if path.exists() else abort(404)

    @app.route("/settings", methods=["GET", "POST"])
    def settings():
        if request.method == "POST":
            key = request.form.get("key", "").strip()
            if request.form.get("forget"):
                games_store.save_local_setting("anthropic_api_key", None, config.LOCAL_SETTINGS_FILE)
            elif key:
                games_store.save_local_setting("anthropic_api_key", key, config.LOCAL_SETTINGS_FILE)
            return redirect(url_for("settings"))
        return render_template("settings.html", key=bool(api_key()), ask_price=agent.MAX_PRICE,
                               costs=_claude_costs(),
                               reader_problem=video_check.missing_ffmpeg())

    def _form_page(cfg, values, found, length=None, game=None):
        return render_template("form.html", v=values, problems=found, game=game,
                               swatches=forms.SWATCHES, positions=forms.POSITIONS, how=forms.HOW,
                               teams=games_store.team_names(cfg["games"]),
                               length=length, key=bool(api_key()),
                               costs=_claude_costs())


def _run_options(form):
    mode = form.get("mode") if form.get("mode") in extract.MODES else "close"
    minutes = 5 if form.get("quick") else None
    key = api_key() if form.get("claude") and not minutes else None
    watch = form.get("watch") if form.get("watch") in auto_analysis.WATCH else "key"
    return {"mode": mode, "minutes": minutes, "claude_key": key, "watch": watch}


def _claude_costs():
    """The most each choice can cost, shown before anything is sent."""
    return {k: auto_analysis.max_close_look_cost(k) for k in auto_analysis.WATCH}


def _form_problems(app, values):
    """Problems with the form, including whether the film itself opens."""
    length, film_problem = None, None
    if values["file"]:
        film_problem, length = check_film(app, config.video_path(values))
    found = forms.problems(values, length)
    if film_problem:
        found["file"] = film_problem
    return found, length


def _rebuild(game_id):
    """Redo the report from what was already watched. Returns a problem or None."""
    try:
        auto_analysis.rebuild(config.get_game(config.load_config(config.GAMES_FILE), game_id))
    except auto_analysis.AnalysisError as err:
        return str(err)
    return None


def check_film(app, path):
    """(problem or None, length in seconds), checked again only when the file changes."""
    path = Path(path)
    try:
        stat = path.stat()
        key = (str(path), stat.st_size, stat.st_mtime)
        if key not in app.checked:
            app.checked[key] = video_check.check(path)
        return app.checked[key]
    except OSError as err:
        return f"Couldn't open that file: {err.strerror or err}", None


# ---------- the report ----------

def _chat_name(source, us, them):
    """The file one matchup's chat is saved under. The check number keeps two names apart
    that look the same once their accents and spaces are gone."""
    if source == "sample":
        return "sample"
    both = f"{us['team']}|{them['team']}".lower()
    return f"{slugify(us['team'])}_vs_{slugify(them['team'])}"[:80] + f"_{zlib.crc32(both.encode()):08x}"


def _ask_form(source, them):
    """What the question box needs, on the Ask page and the summary."""
    return {"ideas": ask_view.ideas(them["team"]), "claude": bool(api_key()) and source == "report",
            "ask_price": agent.MAX_PRICE, "has_key": bool(api_key())}


def _report_pages(app):
    def render(source, page, template):
        us, them = profiles(source)
        if source == "report" and not (us["team"] and them["team"]):
            return redirect(url_for("films"))
        return render_template(template, source=source, page=page, us=us, them=them,
                               **_ask_form(source, them), **report_view.PAGES[page](us, them))

    @app.get("/<any(report,sample):source>")
    def report(source):
        return render(source, "summary", "report_summary.html")

    @app.get("/<any(report,sample):source>/<any(us,them):side>")
    def team(source, side):
        return render(source, side, "report_team.html")

    @app.get("/<any(report,sample):source>/game")
    def game_story(source):
        return render(source, "game", "report_game.html")

    @app.get("/<any(report,sample):source>/plan")
    def plan(source):
        return render(source, "plan", "report_plan.html")

    @app.route("/<any(report,sample):source>/ask", methods=["GET", "POST"])
    def ask(source):
        us, them = profiles(source)
        if not (us["team"] and them["team"]):
            return redirect(url_for("films"))
        name = _chat_name(source, us, them)
        if request.method == "POST":
            question = request.form.get("pick") or request.form.get("question", "")
            # Claude only with the coach's key and the tick, and never for the made-up teams
            key = api_key() if request.form.get("claude") and source == "report" else None
            app.chats.ask(name, question, Facts(us, them), key)
            return redirect(url_for("ask", source=source) + "#latest")
        films = {s["game_id"] for p in (us, them) for s in p["per_game"]}
        return render_template("report_ask.html", source=source, page="ask", us=us, them=them,
                               answers=[ask_view.answer(a, source, films) for a in app.chats.read(name)],
                               waiting=app.chats.waiting(name), **_ask_form(source, them))

    @app.post("/<any(report,sample):source>/ask/clear")
    def clear_chat(source):
        app.chats.clear(_chat_name(source, *profiles(source)))
        return redirect(url_for("ask", source=source))

    @app.get("/api/ask/<any(report,sample):source>")
    def api_ask(source):
        waiting = app.chats.waiting(_chat_name(source, *profiles(source)))
        return jsonify(waiting=bool(waiting), text=waiting["text"] if waiting else "")

    @app.get("/<any(report,sample):source>/packet.pdf")
    def packet(source):
        us, them = profiles(source)
        if not (us["team"] and them["team"]):
            return redirect(url_for("films"))
        with _pdf_lock:
            data = coach_pdf.build_pdf(us, them)
        name = f"{slugify(us['team'])}_vs_{slugify(them['team'])}_coach_packet.pdf"
        return send_file(io.BytesIO(data), "application/pdf", as_attachment=True,
                         download_name=name)


# ---------- small answers for the page's own scripts ----------

def _api(app):
    @app.get("/api/hello")
    def api_hello():
        return jsonify(app="Sportive Scout")          # app.py asks this before starting twice

    @app.get("/api/films/<game_id>")
    def api_state(game_id):
        state = game_state(app, find_game(load(), game_id))
        job = state["job"] or {}
        return jsonify(status=state["status"], label=state["label"],
                       share=job.get("share", 0), text=job.get("text", ""))

    @app.get("/api/videos")
    def api_videos():
        folder = games_store.load_film_folder(config.LOCAL_SETTINGS_FILE)
        found = local_videos.find_videos(local_videos.places_to_look(film_folder=folder))
        home = Path.home()
        return jsonify([{"path": str(v.path), "name": v.path.name, "size": local_videos.gb(v.size),
                         "where": _where(v.path.parent, home), "modified": v.modified}
                        for v in found[:60]])

    @app.get("/api/check")
    def api_check():
        path = local_videos.clean_pasted_path(request.args.get("path", ""))
        if path is None:
            return jsonify(problem="Paste the film's location first."), 422
        if not path.is_absolute():
            path = config.FILM_DIR / path
        problem = local_videos.pasted_path_problem(path)
        length = None
        if not problem:
            problem, length = check_film(app, path)
        if problem:
            return jsonify(problem=problem), 422
        games_store.save_film_folder(path.parent, config.LOCAL_SETTINGS_FILE)
        return jsonify(path=str(path), name=path.name, length=length,
                       size=games_store.size_text(path), long=length > forms.LONG_FILM,
                       in_drive=local_videos.in_google_drive(path))

    @app.get("/api/still")
    def api_still():
        path = local_videos.clean_pasted_path(request.args.get("path", ""))
        if path and not path.is_absolute():
            path = config.FILM_DIR / path
        if path is None or local_videos.pasted_path_problem(path):
            abort(404)
        return film_module.send_still(path, request.args.get("t", 0.0, type=float), 1100)

    @app.post("/api/browse")
    def api_browse():
        try:
            chosen = file_picker.pick_video(
                games_store.load_film_folder(config.LOCAL_SETTINGS_FILE))
        except file_picker.PickerUnavailable as problem:
            return jsonify(problem=str(problem)), 422
        return jsonify(path=str(chosen) if chosen else None)

    @app.post("/api/upload")
    def api_upload():
        clip = request.files.get("clip")
        if not clip or not clip.filename:
            return jsonify(problem="Choose a clip first."), 422
        if Path(clip.filename).suffix.lower().lstrip(".") not in games_store.VIDEO_TYPES:
            return jsonify(problem="That isn't a video file."), 422
        clip.stream.name = clip.filename
        name = games_store.save_upload(_Named(clip), config.FILM_DIR)
        return jsonify(path=str(config.FILM_DIR / name))

    @app.post("/api/drive")
    def api_drive():
        link = drive_link.parse_link(request.form.get("link", ""))
        if not link:
            return jsonify(problem="That doesn't look like a Google Drive link. It starts with "
                                   "https://drive.google.com/"), 422
        kind, drive_id = link
        if kind == "folder":
            try:
                videos = drive_link.list_folder_videos(drive_id)
            except drive_link.DriveError as err:
                return jsonify(problem=str(err)), 422
            if not videos:
                return jsonify(problem="There are no videos in that folder."), 422
            return jsonify(videos=videos)
        app.downloads.start(drive_id)
        return jsonify(download=drive_id)

    @app.get("/api/drive/<drive_id>")
    def api_drive_state(drive_id):
        state = app.downloads.state(drive_id) or abort(404)
        if state["status"] == "done":
            state["path"] = str(config.FILM_DIR / state["note"])
        return jsonify(state)


class _Named:
    """An uploaded clip the way games_store.save_upload wants it."""

    def __init__(self, clip):
        self.name, self.seek, self.read = clip.filename, clip.stream.seek, clip.stream.read


def _where(folder, home):
    try:
        text = str(folder.relative_to(home))
        return "Home folder" if text == "." else text
    except ValueError:
        return str(folder)


def _download_work(drive_id, progress):
    """One Google Drive download, as a background job. Returns the file name."""
    def show(done, total):
        if total:
            progress(done / total, f"{done / 1024 ** 3:.1f} of {total / 1024 ** 3:.1f} GB")
    try:
        return drive_link.download_video(drive_id, config.FILM_DIR, show)
    except drive_link.DriveError as err:
        raise auto_analysis.AnalysisError(str(err)) from err
