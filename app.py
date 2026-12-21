"""Sportive Scout: the local interface.

Run with:  streamlit run app.py
"""
import json
from pathlib import Path

import matplotlib.pyplot as plt
import streamlit as st

from src import (auto_analysis, claude_api, coach_pdf, coach_summary, config, drive_link, file_picker,
                 games_store, local_videos, sample_data, video_check, visualize as viz)
from src.detector import DetectorUnavailable
from src.aggregate import team_profile
from src.analyzer import load_progress
from src.insights import context_notes, game_plan, strengths, weaknesses
from src.report import build, game_plan_markdown

st.set_page_config(page_title="Sportive Scout", page_icon="⚽", layout="wide")


# ---------- data ----------

def source_paths(sample):
    if sample:
        return config.SAMPLE_GAMES_FILE, config.SAMPLE_LOGS_DIR, config.SAMPLE_REPORTS_DIR
    return config.GAMES_FILE, config.LOGS_DIR, config.REPORTS_DIR


def logs_fingerprint(logs_dir):
    """Changes whenever a log file changes, so cached stats refresh."""
    if not logs_dir.exists():
        return ""
    return json.dumps(sorted((p.name, p.stat().st_mtime) for p in logs_dir.glob("*.json")))


@st.cache_data(show_spinner="Crunching the numbers...")
def load_profiles(sample, _fingerprint, _yaml_mtime):
    games_file, logs_dir, _ = source_paths(sample)
    cfg = config.load_config(games_file)
    m = cfg["matchup"]
    return cfg, team_profile(cfg, m["our_team"], logs_dir), team_profile(cfg, m["opponent"], logs_dir)


def show(fig):
    st.pyplot(fig, width="stretch")
    plt.close(fig)


# ---------- team tab ----------

# ---------- summary tab (what a coach reads first) ----------

SUMMARY_ICON = {"use": "🎯", "watch": "⚠️", "fix": "🛠️"}


def summary_tab(us, them):
    summary = coach_summary.build(us, them)
    st.subheader(f"{us['team']} vs {them['team']}")
    st.caption("The three things that matter most from the film, and one drill for this "
               "week. The other pages in the menu above have the full detail.")
    if not summary["takeaways"]:
        st.info("Nothing clear enough to call yet. Analyze more film of both teams, "
                "then come back here.")
        return
    for i, t in enumerate(summary["takeaways"], start=1):
        with st.container(border=True):
            st.markdown(f"{SUMMARY_ICON[t['kind']]} **{t['label'].upper()}**")
            st.markdown(f"#### {i}. {t['title']}")
            st.write(t["action"])
            film = (f" · Check on film at {', '.join(t['timestamps'])}"
                    if t["timestamps"] else "")
            st.caption(coach_summary.times_seen(t) + film)
    d = summary["drill"]
    if d:
        with st.container(border=True):
            st.markdown(f"🏃 **DRILL THIS WEEK** · {d['minutes']} min")
            st.markdown(f"#### {d['name']}")
            st.caption(d["why"])
            st.markdown(f"**Set up:** {d['setup']}  \n**How it works:** {d['how']}  \n"
                        f"**Coaching point:** {d['point']}")
    packet_button(us, them, "summary")
    st.download_button("Download this summary as text", coach_summary.markdown(us, them, summary),
                       file_name="coach_summary.md", icon="📄")


@st.cache_data(show_spinner="Making the PDF...")
def _packet_bytes(_us, _them, fingerprint):
    return coach_pdf.build_pdf(_us, _them)


def packet_button(us, them, where):
    """One click: a 4-page PDF (summary, game plan, both teams) to print or send."""
    data = _packet_bytes(us, them, (us["team"], them["team"], st.session_state.get("_fp")))
    name = f"{viz.slugify(us['team'])}_vs_{viz.slugify(them['team'])}_coach_packet.pdf"
    st.download_button("Download the coach packet (PDF)", data, file_name=name,
                       mime="application/pdf", icon="🖨️", type="primary", key=f"pdf_{where}",
                       help="Summary, game plan and a scouting page for each team. "
                            "Prints on 4 pages; easy to send to assistant coaches.")


def team_tab(p, label):
    st.subheader(f"{p['team']} ({label})")
    if not p["frames_logged"]:
        st.info("No moments logged for this team yet. See **⚙️ Progress** in the menu at the top.")

    poss = p["possession_pct"]
    c = st.columns(6)
    c[0].metric("Possession", f"{poss:.0f}%" if poss is not None else "–")
    c[1].metric("Shots", len(p["shots_for"]))
    c[2].metric("Goals", len(p["goals_for"]))
    c[3].metric("Goals conceded", len(p["goals_against"]))
    c[4].metric("Minutes analyzed", f"{p['minutes_covered']:.0f}")
    c[5].metric("Avg confidence", f"{p['avg_confidence']:.2f}")
    for note in context_notes(p):
        st.caption(note)

    key = p["team"]
    left, right = st.columns(2)
    with left:
        mode = st.radio("Formation", ["Without the ball", "With the ball"], horizontal=True, key=f"form_{key}")
        if mode == "With the ball":
            show(viz.formation_map(p["formation_in"], None, "Shape with the ball",
                                  observed=p.get("positions_in")))
        else:
            show(viz.formation_map(p["formation_out"], p["block_out_main"], "Shape without the ball",
                                  observed=p.get("positions_out")))
    with right:
        mode = st.radio("Ball heat map", ["All frames", "When they have the ball", "When opponents have it"],
                        horizontal=True, key=f"heat_{key}")
        if mode == "All frames":
            show(viz.heat_map(p["heat_all"], "Where the ball is"))
        elif mode == "When they have the ball":
            show(viz.heat_map(p["heat_in"], "Ball location in possession"))
        else:
            show(viz.heat_map(p["heat_out"], "Ball location out of possession", cmap=viz.ORANGES))

    left, right = st.columns(2)
    with left:
        mode = st.radio("Shots", ["Shots taken", "Shots conceded"], horizontal=True, key=f"shots_{key}")
        if mode == "Shots taken":
            show(viz.shot_map(p["shots_for"], "Shots taken"))
        else:
            show(viz.shot_map(p["shots_against"], "Shots conceded", against=True))
    with right:
        show(viz.bar_chart(p["goals_by_position"], "Goals by position", "goals"))
        goals_table(p["goals_for"], "Goals scored")
        goals_table(p["goals_against"], "Goals conceded")

    left, right = st.columns(2)
    with left:
        show(viz.count_map(p["turnovers"], "Where they lose the ball"))
    with right:
        show(viz.possession_chart(p))
        show(viz.side_chart(p["attack_side"], "Final-third attacks by side"))

    left, right = st.columns(2)
    with left:
        findings_list("Strengths", strengths(p), "How to stop it")
    with right:
        findings_list("Weaknesses", weaknesses(p), "How to use it")


def goals_table(goals, title):
    st.markdown(f"**{title}**")
    if not goals:
        st.caption("None logged.")
        return
    rows = [{"Time": g.get("timestamp"), "Minute": _minute(g.get("game_minute")),
             "Position": g.get("position") or "unknown", "How": g.get("build_up") or "unknown"}
            for g in goals]
    st.dataframe(rows, hide_index=True, width="stretch")


def _minute(m):
    return f"{int(m) + 1}'" if m is not None else "?"


def findings_list(title, items, action_label):
    st.markdown(f"### {title}")
    if not items:
        st.caption("Nothing clear enough to call yet.")
    for f in items:
        with st.expander(f"{f['title']}  ·  {f['evidence']}"):
            st.write(f["detail"])
            st.markdown(f"**{action_label}:** {f['action']}")
            if f["timestamps"]:
                st.caption("Check on film at: " + ", ".join(f["timestamps"]))


# ---------- game plan tab ----------

def plan_tab(us, them, sample):
    plan = game_plan(us, them)
    st.subheader(f"Game plan: {us['team']} vs {them['team']}")
    for note in plan["context"]:
        st.caption(note)

    left, right = st.columns(2)
    with left:
        st.markdown("### Exploit their weaknesses")
        for m in plan["exploit"]:
            plan_card(m, "Fits our strength", "success")
        if not plan["exploit"]:
            st.caption("No clear weaknesses yet.")
    with right:
        st.markdown("### Counter their strengths")
        for m in plan["counter"]:
            plan_card(m, "Danger: hits our weakness", "warning")
        if not plan["counter"]:
            st.caption("No clear strengths yet.")

    if plan["fix"]:
        st.markdown("### Our weaknesses they could target")
        for w in plan["fix"]:
            st.error(f"**{w['title']}**: work on this in training this week.")

    left, right = st.columns(2)
    with left:
        st.markdown("### Set pieces")
        for n in plan["set_pieces"]:
            st.write("- " + n)
    with right:
        st.markdown("### First 10-15 minutes checklist")
        for i, c in enumerate(plan["first_15"]):
            st.checkbox(c, key=f"check_{i}")

    st.divider()
    _, _, reports_dir = source_paths(sample)
    images = reports_dir / "images"
    packet_button(us, them, "plan")
    st.download_button("Download game plan (.md)",
                       game_plan_markdown(us, them, plan, images, reports_dir),
                       file_name="game_plan.md")
    if st.button("Save all reports and PNGs to the reports folder"):
        games_file, logs_dir, reports_dir = source_paths(sample)
        reports_dir.mkdir(parents=True, exist_ok=True)
        build(config.load_config(games_file), logs_dir, reports_dir)
        st.success(f"Saved to {reports_dir.relative_to(config.ROOT)}/")


def plan_card(match, match_label, tone):
    item = match["item"]
    with st.container(border=True):
        st.markdown(f"**{item['title']}**  \n`{item['evidence']}`")
        st.write(item["action"])
        if match["matches"]:
            getattr(st, tone)(f"{match_label}: " + "; ".join(match["matches"]))


# ---------- progress tab ----------

def progress_tab(cfg, sample):
    st.subheader("Analysis progress")
    if sample:
        st.info("Sample mode uses generated fake logs, so there is nothing to analyze.")
        return
    for game in cfg["games"]:
        with st.container(border=True):
            st.markdown(f"**{game['id']}**: {game.get('analyzed_team_name')} vs "
                        f"{game.get('other_team_name')}  (`{config.video_label(game)}`)")
            video_ok = config.video_path(game).exists()
            st.write(("✅ video found" if video_ok else "❌ video not found"))
            progress = load_progress(game["id"])
            watched = len(auto_analysis.load_observations(game["id"]))
            if progress.get("pass1"):
                st.write(f"✅ Analyzed ({watched} moments watched)")
            elif watched:
                st.write(f"⏸️ Stopped part way ({watched} moments watched). Press **Analyze "
                         "this game** in **➕ Add & analyze a game** to finish.")
            else:
                st.write("Not analyzed yet. Use **Analyze this game** in **➕ Add & analyze a game**.")
            state = progress.get("pass2")
            if state:
                done, total = len(state["done_batches"]), state["total_batches"]
                st.progress(done / total if total else 0,
                            text=f"Claude: {done}/{total} key moments looked at")


# ---------- add a game tab ----------

def add_game_tab():
    """Coach drops in film, says which team is theirs and what color it wears."""
    st.subheader("Add a game")
    st.write("Add one video of **your team** and one of **the opponent** you're preparing for. "
             "Sportive Scout watches the video right here (players, ball, both teams) "
             "and fills in the scouting report. No other program needed.")

    # 1. the film
    st.markdown("#### 1. The film")
    source = st.radio("Where is the video?", FILM_SOURCES, horizontal=True, key="add_source")
    upload, existing = None, None
    if source == FROM_FIND:
        existing = find_on_computer()
    elif source == FROM_COMPUTER:
        existing = browse_picker()
    elif source == FROM_DRIVE:
        existing = drive_link_picker()
    else:
        upload = st.file_uploader("Drop a short clip here (up to 1 GB)",
                                  type=games_store.VIDEO_TYPES, key="add_upload")
        st.caption("Only for short clips. A full game is too big to send through the web "
                   "page: use **Pick it from this computer** instead, which reads the video "
                   "where it is, with no waiting.")

    # 2. whose film and which team is which
    st.markdown("#### 2. Which team is which")
    whose = st.radio("Who are we analyzing in this video?",
                     ["My team", "The opponent we're scouting"], horizontal=True, key="add_whose")
    team_analyzed = "us" if whose == "My team" else "opponent"
    cfg = config.load_config() if config.GAMES_FILE.exists() else {"matchup": {}, "games": []}
    known = cfg["matchup"].get("our_team" if team_analyzed == "us" else "opponent", "")
    if known in games_store.TEMPLATE_TEAMS:
        known = ""
    left, right = st.columns(2)
    team = left.text_input("Team name" if team_analyzed == "us" else "Opponent's name",
                           value=known, key=f"add_team_{team_analyzed}")
    other = right.text_input("Who are they playing in this video?", key="add_other")
    label = team or ("your team" if team_analyzed == "us" else "the opponent")

    # 3. colors
    st.markdown(f"#### 3. What color is {label} wearing?")
    analyzed_kit = kit_picker(label, "add_kit_a", default_shirt=0)
    st.markdown(f"**And {other or 'the other team'}?** (so the two teams can be told apart)")
    other_kit = kit_picker(other or "the other team", "add_kit_b", default_shirt=2)

    # 4. direction + clock
    st.markdown("#### 4. Kickoff details")
    direction = st.radio(f"In the first half, which side of the screen does {label} attack?",
                         ["Right →", "← Left"], horizontal=True, key="add_dir")
    st.caption("Look at kickoff: the goal they shoot at in the first half. "
               "Teams switch sides at halftime; the app handles that.")
    c = st.columns(3)
    kickoff = c[0].text_input("Kickoff happens at video time", "00:00", key="add_ko",
                              help="As shown in your video player, like 02:15")
    half_end = c[1].text_input("1st half ends at (optional)", key="add_h1",
                               help="Skips the halftime break")
    second = c[2].text_input("2nd half kicks off at (optional)", key="add_h2")
    with st.expander("More about the game (optional, makes the report smarter)"):
        c = st.columns(3)
        score = c[0].text_input(f"Final score ({label} first)", placeholder="2-1", key="add_score")
        strength = c[1].selectbox("Other team compared to them", ["similar", "weaker", "stronger"],
                                  key="add_strength")
        playoff = c[2].checkbox("Playoff game", key="add_playoff")
        notes = st.text_area("Notes", key="add_notes",
                             placeholder="Rainy, star striker was out, ...")

    st.markdown("#### 5. Save it")
    problems = add_game_problems(upload, existing, source, team, other, [kickoff, half_end, second])
    if problems:
        st.warning("Before you can save:\n" + "\n".join(f"- {p}" for p in problems))
    if st.button("💾 Save game", type="primary", disabled=bool(problems)):
        with st.spinner("Saving the video..."):
            file_name = games_store.save_upload(upload) if upload else existing
        taken = {g["id"] for g in cfg["games"]}
        entry = games_store.build_entry({
            "id": games_store.make_game_id(team, other, taken),
            "file": file_name, "team_analyzed": team_analyzed,
            "analyzed_team_name": team.strip(), "other_team_name": other.strip(),
            "analyzed_kit": analyzed_kit, "other_kit": other_kit,
            "attacking_direction": "right" if direction.startswith("Right") else "left",
            "kickoff_time": kickoff.strip(), "first_half_end": half_end.strip(),
            "second_half_start": second.strip(), "final_score": score.strip(),
            "opponent_strength": strength, "playoff": playoff, "notes": notes.strip()})
        game_id = games_store.add_game(entry)
        st.session_state["prep_game"] = game_id
        st.cache_data.clear()
        st.success(f"Saved **{game_id}**: {team} in {analyzed_kit}. "
                   "Now click **Analyze this game** just below.")

    prepare_section()


FROM_FIND = "Pick it from this computer"
FROM_COMPUTER = "Open a file window"
FROM_DRIVE = "Paste a Google Drive link"
FROM_UPLOAD = "Upload a short clip"
FILM_SOURCES = [FROM_FIND, FROM_COMPUTER, FROM_DRIVE, FROM_UPLOAD]


@st.cache_data(ttl=60, show_spinner="Looking for game videos on this computer...")
def _found_videos(film_folder):
    return local_videos.find_videos(local_videos.places_to_look(film_folder=film_folder))


def find_on_computer():
    """The main way in: a list of the videos already on this computer (Downloads,
    Desktop, Movies, Google Drive for desktop, ...), plus a box to paste a location.

    The video is read where it is. Nothing is sent through the web page or copied,
    so a 6 GB film is ready as fast as a 6 MB one. Returns the full path, or None.
    """
    folder = games_store.load_film_folder()
    found = _found_videos(str(folder) if folder else None)
    pasted_text = st.text_input(
        "Paste where the video is (optional)", key="find_pasted",
        placeholder="/Users/you/Downloads/game.mp4   or   C:\\Users\\you\\Downloads\\game.mp4",
        help="Mac: in Finder, right-click the video, hold the Option key, click "
             "**Copy ... as Pathname**. Windows: hold Shift, right-click the video, "
             "click **Copy as path**. Then paste here.")
    pasted = local_videos.clean_pasted_path(pasted_text)
    if pasted:
        problem = local_videos.pasted_path_problem(pasted)
        if problem:
            st.error(problem)
            return None
        return ready_check(pasted)
    if not found:
        st.info("No game videos found in Downloads, Desktop, Movies, Videos, Documents or "
                "Google Drive. Paste the video's location above, or use **Open a file "
                "window**.")
        return None
    labels = {str(v.path): v.label() for v in found}
    chosen = st.selectbox(f"Videos on this computer ({len(found)} found, newest first)",
                          list(labels), format_func=labels.get, key="find_pick")
    if st.button("🔄 Look again", key="find_refresh",
                 help="Just downloaded or moved a video? Click to look again."):
        _found_videos.clear()
        st.rerun()
    return ready_check(Path(chosen)) if chosen else None


def ready_check(path):
    """Opens the video right away and says if it's ready, so a bad file is caught
    before Save, not 20 minutes into an analysis. Returns the path text or None."""
    try:
        problem, seconds = checked_video(path)
    except OSError as err:
        problem, seconds = f"Couldn't open that file: {err}", None
    if problem:
        st.error(problem)
        return None
    minutes = int(seconds // 60)
    length = f"{minutes // 60} h {minutes % 60:02d} min" if minutes >= 60 else f"{minutes} min"
    st.success(f"✅ Ready: **{path.name}** ({length}, {games_store.size_text(path)}). "
               "Read right where it is, nothing is copied.")
    if local_videos.in_google_drive(path):
        st.caption("It's in Google Drive for desktop. So it doesn't have to stream from the "
                   "internet while it's analyzed, right-click it in Finder / File Explorer "
                   "and choose **Available offline** (or **Make available offline**).")
    games_store.save_film_folder(path.parent)
    return str(path)


def browse_picker():
    """A Browse button that opens the computer's own file window.

    The video is read where it is (Google Drive for desktop folder, Downloads,
    a USB drive, ...), never copied, so any size works. Returns the full path.
    """
    st.caption("A file window opens. It sometimes opens **behind** your browser: if "
               "nothing seems to happen, look in the Dock / taskbar. It closes by itself "
               "after 3 minutes. Easier: **Pick it from this computer**.")
    if st.button("📂 Browse...", key="browse_btn"):
        try:
            with st.spinner("Waiting for you to pick the video in the file window..."):
                chosen = file_picker.pick_video(games_store.load_film_folder())
        except file_picker.PickerUnavailable as problem:
            st.session_state["browse_problem"] = str(problem)
        else:
            st.session_state.pop("browse_problem", None)
            if chosen:
                st.session_state["browsed_video"] = str(chosen)
                games_store.save_film_folder(chosen.parent)   # next Browse starts here
    if st.session_state.get("browse_problem"):
        st.error(st.session_state["browse_problem"] +
                 " Use **Pick it from this computer** instead.")
        return None
    chosen = st.session_state.get("browsed_video")
    if not chosen:
        return None
    path = Path(chosen)
    if not path.exists():
        st.error("That video isn't there anymore. Click Browse... and pick it again.")
        return None
    return ready_check(path)


def drive_link_picker():
    """Paste a Google Drive share link; the app downloads the video into film/."""
    link = st.text_input("Paste the Google Drive link", key="drive_link",
                         placeholder="https://drive.google.com/file/d/...")
    with st.expander("Where do I get the link?"):
        st.markdown(DRIVE_HELP)
    if not link.strip():
        return None
    parsed = drive_link.parse_link(link)
    if not parsed:
        st.caption("⚠️ That doesn't look like a Google Drive link. It should start with "
                   "https://drive.google.com/")
        return None
    kind, drive_id = parsed
    if kind == "folder":
        videos = drive_folder_videos(drive_id)
        if videos is None:
            return None
        if not videos:
            st.info("No videos in that folder.")
            return None
        pick = st.selectbox("Pick the video", videos, format_func=lambda v: v["name"],
                            key="drive_pick")
        drive_id = pick["id"]

    done = st.session_state.setdefault("drive_downloads", {})
    if drive_id in done and (config.FILM_DIR / done[drive_id]).exists():
        return done[drive_id] if ready_check(config.FILM_DIR / done[drive_id]) else None
    st.caption("The app copies the video into its film/ folder. A 5 GB film can take "
               "10-30 minutes on home internet. Keep this page open while it downloads; "
               "if it stops, click the button again and it picks up where it left off.")
    if st.button("⬇️ Get the video", key="drive_get"):
        bar = st.progress(0.0, text="Starting the download...")

        def show(done_bytes, total):
            if total:
                bar.progress(min(done_bytes / total, 1.0),
                             text=f"Downloading: {done_bytes / 1024 ** 3:.1f} of "
                                  f"{total / 1024 ** 3:.1f} GB")
        try:
            name = drive_link.download_video(drive_id, progress=show)
        except drive_link.DriveError as problem:
            bar.empty()
            st.error(str(problem))
            return None
        done[drive_id] = name
        st.rerun()
    return None


@st.cache_data(ttl=600, show_spinner="Looking in the folder...")
def _drive_folder(folder_id):
    return drive_link.list_folder_videos(folder_id)


def drive_folder_videos(folder_id):
    """The folder's videos, or None (with a message shown) if Drive said no."""
    try:
        return _drive_folder(folder_id)
    except drive_link.DriveError as problem:
        st.error(str(problem))
        return None


DRIVE_HELP = """
1. Open [Google Drive](https://drive.google.com) and find the game video
   (or the folder of game videos).
2. Right-click it and click **Share**.
3. Under **General access**, change *Restricted* to **Anyone with the link**.
4. Click **Copy link**, then paste it in the box above.

A folder link lists the videos in it so you can pick one.

For a big game film (a few GB), Google Drive sometimes refuses to hand it to the app.
If that happens, download it from Drive in your browser and use **Pick it from this
computer** instead; that never hits Drive's limit.
"""


def kit_picker(team_label, key, default_shirt):
    """Shirt + shorts color dropdowns. Returns text like "red shirts, white shorts"."""
    c = st.columns([1, 1, 2])
    colors = games_store.KIT_COLORS
    shirt = c[0].selectbox("Shirt", colors, index=default_shirt, key=f"{key}_shirt")
    shorts = c[1].selectbox("Shorts", colors, index=default_shirt, key=f"{key}_shorts")
    details = c[2].text_input("Anything else? (optional)", key=f"{key}_details",
                              placeholder="black sleeves, striped socks, GK in green")
    return games_store.kit_description(shirt, shorts, details)


def add_game_problems(upload, existing, source, team, other, times):
    """Things that must be fixed before the game can be saved."""
    problems = []
    if source == FROM_UPLOAD and upload is None:
        problems.append("Drop in a clip first.")
    if source != FROM_UPLOAD and not existing:
        problems.append("Pick a video that shows ✅ Ready.")
    if not team.strip():
        problems.append("Type the team name.")
    if not other.strip():
        problems.append("Type who they're playing in this video.")
    for t in times:
        try:
            config.parse_time(t.strip())
        except ValueError:
            problems.append(f"'{t}' isn't a time. Use mm:ss, like 02:15.")
    return problems


def prepare_section():
    """Step 6: the Analyze button. Watches the whole game right here in the app
    (free player and ball tracking), then fills in the report."""
    st.divider()
    st.markdown("#### 6. Analyze the game")
    games = []
    if config.GAMES_FILE.exists():
        games = [g for g in config.load_config()["games"]
                 if g["id"] not in games_store.TEMPLATE_IDS]
    if not games:
        st.button("▶️ Analyze this game", type="primary", disabled=True, key="prep_none")
        st.caption("Save the game above first, then this button turns on.")
        return
    game = pick_game_to_analyze(games)
    if not config.video_path(game).exists():
        st.error(f"Video not found: {config.video_label(game)}. If it's in Google Drive, "
                 "check that Google Drive is running.")
        return
    problem = checked_video_problem(config.video_path(game))
    if problem:
        st.error(problem)
        return
    key = api_key()
    with st.expander("Analysis settings (optional)"):
        depth = st.radio(
            "Which version?",
            ["Fast: best for full games", "Regular: every 4 seconds"],
            key="prep_mode", horizontal=True,
            help="Both watch the whole game. Fast looks every 8 seconds (roughly 10-20 "
                 "minutes for a full game on a normal laptop). Regular looks every 4 "
                 "seconds: more turnovers and presses are caught, but it takes about twice "
                 "as long.")
        mode = "fast" if depth.startswith("Fast") else "regular"
        quick = st.checkbox("Quick test: only the first 5 minutes", key="prep_quick",
                            help="About a minute. Handy to check the team colors and times "
                                 "are right before a full game.")
        choices = close_look_choices(game, mode) if key else {}
    st.session_state["prep_choices"] = choices
    use_claude = False
    if key:
        use_claude = st.checkbox(
            f"Also let Claude look at the key moments (shots, set pieces, crosses): about "
            f"${auto_analysis.max_close_look_cost():.2f} at most on your Anthropic account",
            value=True, key="prep_claude")
    else:
        st.caption("Free. Want shots, set pieces and crosses too? Add an Anthropic API key "
                   "under **Settings** in the sidebar.")
    if st.button("▶️ Analyze this game", type="primary", key="prep_full"):
        if choices:
            games_store.update_game(game["id"], choices)
            game = config.get_game(config.load_config(), game["id"])
        run_analysis(game, mode, 5 if quick else None, key if use_claude else None)
    show_results(game["id"])


def run_analysis(game, mode, minutes, claude_key=None):
    """One click does it all: free tracking, then (with a key) Claude's look at the
    key moments, with one progress bar. The report is filled in at the end."""
    bar = st.progress(0.0, text="Starting...")
    st.caption("Keep this page open. If it stops (or you close it), press Analyze again: "
               "it picks up where it left off.")
    tracking_share = 0.8 if claude_key else 1.0

    def progress(share, text, start=0.0, size=tracking_share):
        bar.progress(min(max(start + share * size, 0.0), 1.0), text=text)
    try:
        summary = auto_analysis.run(game, mode, minutes, progress)
    except (auto_analysis.AnalysisError, DetectorUnavailable) as err:
        bar.empty()
        st.error(str(err))
        return
    except Exception as err:          # broken video, ffmpeg missing, ...
        bar.empty()
        st.error(f"Couldn't analyze the video: {err}")
        return
    if claude_key:
        summary["claude"] = claude_step(game, claude_key, lambda share, text: progress(
            share, text, start=tracking_share, size=1 - tracking_share))
    st.session_state[f"summary_{game['id']}"] = summary
    st.cache_data.clear()
    st.rerun()          # redraw the page so the report uses the new log


def claude_step(game, key, progress):
    """Claude's look at the key moments. A problem here never loses the free analysis:
    it comes back as {"error": "..."} and is shown with the results."""
    progress(0.0, "Finding the key moments...")
    try:
        found = auto_analysis.prepare_close_looks(game)
        if not found["moments"]:
            return {"moments": 0, "spent": 0.0}
        return auto_analysis.send_close_looks(game, key, progress)
    except claude_api.ApiKeyProblem as err:
        return {"error": str(err)}
    except ValueError as err:        # Claude wrote something the log can't use
        return {"error": f"One answer from Claude couldn't be used ({err}). Press Analyze "
                         "again to retry; finished moments are kept."}
    except Exception as err:
        return {"error": f"Claude's part stopped: {err}. Press Analyze again to retry."}


def show_results(game_id):
    """After a run: what was found, how sure it is, and the team-color check."""
    summary = st.session_state.get(f"summary_{game_id}")
    check = auto_analysis.tracking_dir(game_id) / "team_check.jpg"
    if not summary and not check.exists():
        return
    if summary:
        st.success(f"Done: the app watched {summary['frames']} moments of the game, and "
                   "the report is ready.")
        st.button("📊 Open the report", type="primary", key=f"open_report_{game_id}",
                  on_click=open_report)
        st.caption("You can also get to every page of the report from the menu at the "
                   "very top of the page.")
        c = st.columns(4)
        c[0].metric("Wide shots of play", summary["wide_frames"])
        c[1].metric("Ball found", f"{summary['ball_seen_share']:.0%}")
        c[2].metric("Turnovers", summary["turnovers"])
        c[3].metric("Presses", summary["presses"])
        claude = summary.get("claude")
        if claude and claude.get("error"):
            st.warning(f"The free analysis is done, but Claude's part didn't finish: "
                       f"{claude['error']}")
        elif claude and claude["moments"]:
            looked = claude.get("sent", claude["moments"])
            st.info(f"Claude also looked at {looked} key moments (cost about "
                    f"${claude['spent']:.2f}): shots, set pieces and crosses are in the report.")
            if claude.get("skipped"):
                st.caption(f"{claude['skipped']} moment(s) came back without a usable answer, "
                           "so the report uses the free tracking there instead.")
        elif claude:
            st.info("Claude had no key moments to look at. Add goal times or your own "
                    "times in the settings to give it some.")
        if summary["kits_look_alike"]:
            st.warning("The two kits look alike on this film, so some players may be put on "
                       "the wrong team. Check the picture below.")
    if check.exists():
        st.markdown("**Check the teams:** 🟦 blue boxes = the team you're analyzing, "
                    "🟥 red boxes = the other team, 🟨 yellow boxes = referees. Goalkeepers get "
                    "their team's color with a **GK** tag; the white circle is the ball. If the "
                    "teams are swapped, fix the kit colors above and analyze again.")
        st.image(str(check), width="stretch")


def api_key():
    """The Anthropic API key: typed in Settings, else saved, else from the environment."""
    import os
    typed = st.session_state.get("api_key_input", "").strip()
    if typed:
        return typed
    saved = games_store.load_local_setting("anthropic_api_key")
    if saved:
        return saved
    try:
        secret = st.secrets.get("ANTHROPIC_API_KEY")
    except Exception:                     # no secrets file
        secret = None
    return secret or os.environ.get("ANTHROPIC_API_KEY")


def settings_sidebar():
    """Sidebar settings: the optional Claude API key."""
    with st.sidebar.expander("⚙️ Settings"):
        st.markdown("**Claude API key (optional)**")
        st.caption("Only needed for Claude's look at key moments (shots, set pieces, crosses). Everything else is "
                   "free. Get a key at [console.anthropic.com](https://console.anthropic.com) "
                   "(API keys); it's billed by use, separate from a Claude Pro plan.")
        saved = games_store.load_local_setting("anthropic_api_key")
        st.text_input("API key", type="password", key="api_key_input",
                      placeholder="saved ✓" if saved else "sk-ant-...")
        typed = st.session_state.get("api_key_input", "").strip()
        if typed and st.button("Remember on this computer", key="api_key_save"):
            games_store.save_local_setting("anthropic_api_key", typed)
            st.success("Saved in local_settings.yaml on this computer (never shared through git).")
        if saved and st.button("Forget the saved key", key="api_key_forget"):
            games_store.save_local_setting("anthropic_api_key", None)
            st.rerun()
        st.caption("✅ Key ready" if api_key() else "No key: free tracking only")


def checked_video_problem(path):
    """video_check.video_problem, re-run only when the file changes."""
    return checked_video(path)[0]


def checked_video(path):
    """(problem or None, length in seconds), re-checked only when the file changes."""
    path = Path(path)
    if not path.exists():
        return f"The video isn't there: {path}", None
    stat = path.stat()
    return _video_check(str(path), stat.st_size, stat.st_mtime)


@st.cache_data(show_spinner="Opening the video to check it...")
def _video_check(path, size, mtime):
    return video_check.check(path)


def pick_game_to_analyze(games):
    """The saved game to analyze (a dropdown only when there's more than one)."""
    ids = [g["id"] for g in games]
    pick = st.session_state.get("prep_game")
    index = ids.index(pick) if pick in ids else len(ids) - 1
    if len(ids) > 1:
        index = ids.index(st.selectbox("Which game?", ids, index=index, key="prep_select"))
    game = games[index]
    st.caption(f"{game['analyzed_team_name']} ({game['kit_colors'].get('analyzed_team')}) vs "
               f"{game['other_team_name']} ({game['kit_colors'].get('other_team')}), "
               f"video `{config.video_label(game)}`")
    return game


def close_look_choices(game, mode):
    """What Claude looks at closely: focus areas, the coach's own times, sound."""
    st.markdown("**What should Claude look at closely?**")
    labels = {"shots": "Shots", "set_pieces": "Set pieces", "turnovers": "Turnovers",
              "pressing": "Pressing", "counters": "Counter attacks",
              "crosses_long_balls": "Crosses and long balls"}
    focus = st.multiselect(
        "Focus areas", list(labels), default=[f for f in game["focus"] if f in labels],
        format_func=labels.get, key="prep_focus",
        help="With an API key: every time the tracking finds one of these, Claude takes a "
             "closer look. Free tracking finds turnovers and pressing; shots need Claude "
             "or the goal times you typed in.")
    must = st.text_input(
        "Plays you always want looked at (video times, comma separated)",
        ", ".join(game["must_see"]), placeholder="12:30, 55:10", key="prep_must",
        help="Any play you care about, even if nobody in the crowd did.")
    use_sound = True
    if mode == "fast":
        use_sound = st.checkbox(
            "Use crowd noise to find big moments", value=game.get("use_sound", True),
            key="prep_sound",
            help="Turn off if the film has music over it. Muted or silent film is "
                 "detected by itself. Replays are always used in fast mode.")
    times = [t.strip() for t in must.split(",") if t.strip()]
    bad = [t for t in times if not _is_time(t)]
    if bad:
        st.warning(f"Not a time, will be ignored: {', '.join(bad)}. Use mm:ss.")
    return {"focus": focus or ["shots"], "must_see": [t for t in times if t not in bad],
            "use_sound": use_sound}


def _is_time(text):
    try:
        return config.parse_time(text) is not None
    except ValueError:
        return False


# ---------- page ----------

def main():
    viz.use_theme(st.context.theme.type == "dark")     # charts match the app's theme
    st.title("⚽ Sportive Scout")
    real = real_games_exist()
    choice = st.sidebar.radio("Data", ["Sample (fake demo)", "My games (games.yaml)"],
                              index=1 if real else 0)
    sample = choice.startswith("Sample")
    show_version()
    settings_sidebar()
    if sample:
        sample_data.ensure()
        st.warning("You are looking at **fake demo data**. Switch to *My games* in the sidebar "
                   "once your film has been analyzed.")

    games_file, logs_dir, _ = source_paths(sample)
    cfg = config.load_config(games_file) if games_file.exists() else {"matchup": {}, "games": []}
    m = cfg["matchup"]
    if not sample and (not real or not m.get("our_team") or not m.get("opponent")):
        st.info("Add a video of **your team** and one of **the opponent** to get a scouting "
                "report and game plan.")
        add_game_tab()
        return
    cfg, us, them = load_profiles(sample, logs_fingerprint(logs_dir), games_file.stat().st_mtime)
    st.session_state["_fp"] = (sample, logs_fingerprint(logs_dir), games_file.stat().st_mtime)

    st.sidebar.markdown(f"**Your team:** {us['team']}  \n**Opponent:** {them['team']}")
    st.sidebar.caption("Fields are drawn with the team attacking left → right; "
                       "the top touchline is their left side.")

    page = report_menu(us, them)
    if page == "summary":
        summary_tab(us, them)
    elif page == "us":
        team_tab(us, "your team")
    elif page == "them":
        team_tab(them, "opponent")
    elif page == "plan":
        plan_tab(us, them, sample)
    elif page == "add":
        if sample:
            st.info("Switch to *My games* in the sidebar to add your own film.")
        else:
            add_game_tab()
    else:
        progress_tab(cfg, sample)


PAGES = ["summary", "us", "them", "plan", "add", "progress"]


def report_menu(us, them):
    """The big menu at the top of the page (report pages + adding a game).
    Kept in st.session_state["page"], so a button elsewhere can open a page."""
    names = {"summary": "⭐ Summary", "us": f"🔵 {us['team']} (you)",
             "them": f"🔴 {them['team']} (opponent)", "plan": "📋 Game plan",
             "add": "➕ Add & analyze a game", "progress": "⚙️ Progress"}
    if st.session_state.get("page") not in PAGES:
        st.session_state["page"] = "summary"
    st.markdown("##### 📊 Your report")
    st.segmented_control("Pages", PAGES, format_func=names.get, key="page",
                         label_visibility="collapsed", on_change=_keep_a_page)
    st.divider()
    return st.session_state.get("page") or st.session_state.get("_last_page", "summary")


def _keep_a_page():
    """Clicking the open page again would leave none open: stay on it instead."""
    if st.session_state.get("page") is None:
        st.session_state["page"] = st.session_state.get("_last_page", "summary")
    st.session_state["_last_page"] = st.session_state["page"]


def open_report():
    """Button callback: jump to the report's Summary page."""
    st.session_state["page"] = st.session_state["_last_page"] = "summary"


def show_version():
    """Sidebar footer: which version is running, and whether video can be read."""
    problem = video_check.missing_ffmpeg()
    st.sidebar.divider()
    st.sidebar.caption(f"App version: {config.APP_VERSION}  \n"
                       + ("❌ Video reader missing: " + problem if problem
                          else "✅ Video reader ready"))


def real_games_exist():
    """True once games.yaml has a game that isn't one of the shipped examples."""
    if not config.GAMES_FILE.exists():
        return False
    return any(g["id"] not in games_store.TEMPLATE_IDS for g in config.load_config()["games"])


main()
