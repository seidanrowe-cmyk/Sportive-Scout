# Sportive Scout

Soccer film analysis: upload your team's game and your opponent's game, get heat maps,
formations, shot maps, strengths and weaknesses for both teams, and a game plan for
the matchup.

## Easiest way to start (no typing)
Install Python from [python.org](https://www.python.org/downloads/), then double-click
**Start Sportive Scout (Mac).command** or **Start Sportive Scout (Windows).bat**. The
first start sets everything up inside this folder; after that it opens in seconds.
[COACH_GUIDE.md](COACH_GUIDE.md) walks through it in plain language.

## Setup by hand (once)
Needs Python 3.10 to 3.14. ffmpeg (the free program that reads video) comes with `pip install -r requirements.txt`, so there's nothing else to install.
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt   # requirements.txt alone if you won't run the tests
```

## Try the app with fake demo data
```bash
streamlit run app.py
```
Or in VS Code: **Run and Debug → "Sportive Scout app"**. The app opens in your browser
in *Sample (fake demo)* mode. The teams in it are made up.

## Run the tests
```bash
python -m pytest
```
Every test should pass. They check the stats, the strengths/weaknesses rules, the
game-plan matching and the formation drawings using small hand-made logs.

## Analyze real games
**The easy way (in the app):** run `streamlit run app.py`, pick *My games* in the
sidebar, and use the **Add a game** screen:
1. Pick the video. Easiest ways first:
   - **Pick it from this computer** (the default): the app lists the game videos it
     finds in Downloads, Desktop, Movies, Videos, Documents, `film/` and the Google
     Drive for desktop folder, newest first. Pick one, or paste the video's location
     (Mac: Option + right-click → *Copy as Pathname*; Windows: Shift + right-click →
     *Copy as path*). The video is read where it is, never uploaded or copied, so a
     6 GB film is ready at once. The app opens it straight away and shows
     **✅ Ready** with its length, or says plainly what's wrong with the file.
     Only works when the app runs on your own computer (not in a Codespace).
   - **Open a file window**: the computer's normal Finder / File Explorer window. It
     can open behind the browser; it closes by itself after 3 minutes.
   - **Paste a Google Drive link**: in Drive, right-click the video (or its folder),
     **Share**, set General access to **Anyone with the link**, **Copy link**, paste it.
     The app downloads it into `film/` (a 5 GB film can take 10-30 minutes, and Drive
     sometimes refuses big films). Works in a Codespace too.
   - **Upload a short clip**: up to 1 GB. Full games are too big to send through the
     web page (the browser has to push every byte and the app holds it in memory), so
     bigger files are refused straight away instead of hanging.
2. Say whether it's your team or the opponent, type the team names, and pick each
   team's shirt and shorts colors.
3. Pick which side of the screen they attack in the 1st half, and the kickoff time.
4. Click **Save game**, then **Quick test: first 5 min** (about a minute) or
   **Analyze this game**. A progress bar shows how far along it is. A full game takes
   roughly 10-20 minutes in Fast mode on a normal laptop. If it stops, press the button
   again: it picks up where it left off.
5. Look at the **team check** picture: blue boxes should be the team you're analyzing,
   red boxes the other team. Then open the report tabs at the top.
6. Optional: with an Anthropic API key (sidebar, **Settings**), click **Find the key
   moments**, check the price, and **Send** them to Claude for shots, crosses and set
   pieces.
Do this once for your team's video and once for the opponent's. Nothing has to be
copied into Claude Code or VS Code.

### How the app watches a game (free, on your computer)
- **Players and ball:** YOLOX-S, a free object-finder model (Apache 2.0 license), run
  with onnxruntime. Downloaded once (35 MB) into `models/`.
- **Which team:** each player's shirt color, grouped over the whole game and matched to
  the kit colors you picked.
- **Where on the pitch:** the halfway line when it's on screen, otherwise how much the
  pitch's stripes and lines lean (they lean more the further the camera turns toward a
  goal), plus player height for distances.
- **Events:** turnovers (the ball changes team and stays there) and presses (3+ players
  near the ball in the other team's half).
- **Can't see:** shots, crosses, set pieces, shirt numbers. Goals come from the goal
  times you type in; the rest from the optional Claude close look.

How accurate (tested on two 30-second pro broadcast clips, not yet on a full game or
high school film): teams told apart correctly for nearly every player when kits differ;
pitch positions within roughly 5-15 m (fine for 6 x 4 heat-map zones, not exact
distances); the ball is found in about a third to most of the wide shots, so possession
and turnovers come from those frames only. Formation reads need 8+ players of one team
on screen, so they fill in over a whole game.

**Command line:** `python -m src.auto_analysis --game GAME_ID --mode fast` (add
`--minutes 5` for a test).

**By hand:** put the videos in `film/` (or set `file:` to the video's full path), fill in `games.yaml` (team names, kit colors,
attacking direction, kickoff and 2nd-half start times, goal times), then run
`python -m src.auto_analysis --game GAME_ID --minutes 5`.

**Older way (still works):** `python -m src.extract --game GAME_ID` makes frame grids
that Claude Code can log by hand (see CLAUDE.md). The frame filter's dropped frames are
in `frames/GAME_ID/pass1/skipped_preview.jpg`.

## The coach packet (PDF)
On the **⭐ Summary** or **📋 Game plan** page, click **Download the coach packet (PDF)**.
You get 4 printable pages: the summary and drill, the game plan, and a scouting page
for each team. From the command line: `python -m src.coach_pdf` (add `--sample` for the demo).

## Landing page
`docs/index.html` is a one-page site that explains the app to coaches. To put it online
for free: on GitHub, **Settings → Pages → Build and deployment → Deploy from a branch**,
pick `main` and `/docs`, then **Save**. It appears at
`https://seidanrowe-cmyk.github.io/Sportive-Scout/` a minute later.

## Two versions: Fast and Regular
Both versions watch the **whole game**:
- **Fast:** a frame every 8 seconds. Roughly 10-20 minutes for a full game.
- **Regular:** a frame every 4 seconds. Catches more turnovers and presses; takes
  about twice as long.

### What gets a closer look (pass 2)
After the first pass, some moments get a slower, closer look. The coach decides most
of them (in the app under **What should get a closer look?**, or in games.yaml):
| Source | Version | What it is |
|---|---|---|
| Goals | both | Goal times typed into games.yaml |
| Your own times (`must_see`) | both | Any play you want, flashy or not, e.g. `12:30, 55:10` |
| Focus areas (`focus`) | both | Every logged event of that kind: shots (default), set pieces, turnovers, pressing, counters, crosses/long balls |
| Crowd noise (`use_sound`) | fast | Loud spikes in the sound. Skipped by itself if the film has no sound or is muted; turn it off for film with music over it |
| Replays | fast | A long run of close-ups/replays right after live play usually means the broadcast is replaying something. Works with no sound |

The close look needs an API key. The app caps it at 40 moments per game and shows the
price first (about 3-5 cents per moment with Claude Opus 5.5).

## How it works
| Step | File | What it does |
|---|---|---|
| Extract | `src/extract.py` | Pass 1: a frame every 4s in 2x2 grids (fast mode: every 8s, 3x3). Pass 2: a closer look at key moments |
| Key moments | `src/moment_finder.py` | Picks pass 2 moments: goals, your own times, focus areas, and in fast mode crowd noise and replays |
| Filter | `src/frame_filter.py` | Drops close-ups/replays and thins quiet play before grids are built, so Claude looks at fewer images |
| Watch (free) | `src/auto_analysis.py`, `src/tracking.py`, `src/detector.py`, `src/pitch.py`, `src/teams.py` | The Analyze button: players, ball, teams, pitch positions, turnovers, presses -> the log |
| Close look (optional) | `src/claude_api.py` | Sends key-moment grids to Claude with your API key: shots, crosses, set pieces |
| Log format | `src/analyzer.py` | Checks each log entry and flips screen positions to team-relative ones |
| Stats | `src/aggregate.py` | Possession, heat maps, shapes, shots, goals by position, turnovers |
| Insights | `src/insights.py` | Strengths, weaknesses, counters, and the game plan |
| Visuals | `src/visualize.py` | Field drawings and charts |
| Reports | `src/report.py` | Markdown reports + PNGs in `reports/` |
| Coach packet | `src/coach_pdf.py` | One 4-page PDF to print or send: summary, game plan, a scouting page per team (`python -m src.coach_pdf`) |
| Interface | `app.py` | Streamlit page with team tabs, game plan, Analyze button and progress |
