# Sportive Scout

Soccer film analysis: upload your team's game and your opponent's game, get heat maps,
formations, shot maps, strengths and weaknesses for both teams, and a game plan for
the matchup.

## Setup (once)
Needs Python 3 and ffmpeg, the free program that reads video (Mac: `brew install ffmpeg`, Windows: `winget install ffmpeg`). The app tells you if it is missing.
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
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
   - **Browse my computer**: click **Browse...** and pick the video in your computer's
     normal file window (Finder or File Explorer), for example in your Google Drive
     for desktop folder. It's read right where it is, never copied, so any size works.
     With Google Drive, right-click the video and choose **Available offline** first.
     Only works when the app runs on your own computer (not in a Codespace).
   - **Paste a Google Drive link**: in Drive, right-click the video (or its folder),
     **Share**, set General access to **Anyone with the link**, **Copy link**, paste it.
     The app downloads it into `film/` (a 5 GB film can take 10-30 minutes). Works in a
     Codespace too.
   - **Upload it here**: up to 8 GB, but the whole file has to fit in memory.
   - **It's in the app's film/ folder**: if you copied it there yourself.
2. Say whether it's your team or the opponent, type the team names, and pick each
   team's shirt and shorts colors.
3. Pick which side of the screen they attack in the 1st half, and the kickoff time.
4. Click **Save game**, then **Quick test: first 5 minutes** (or **Whole game**).
5. In Claude Code, say "log the next batch for GAME_ID" (the app shows the exact line).
Do this once for your team's video and once for the opponent's.

**By hand:** put the videos in `film/` (or set `file:` to the video's full path), fill in `games.yaml` (team names, kit colors,
attacking direction, kickoff and 2nd-half start times, goal times), then run
`python -m src.extract --game GAME_ID --minutes 5` and look at the grids in
`frames/GAME_ID/pass1/`.

**Check the frame filter:** open `frames/GAME_ID/pass1/skipped_preview.jpg`. It shows
frames the filter dropped (close-ups, replays, quiet play). If you see live wide play in
it, the filter is too strict: lower `MIN_GRASS_SHARE` in `src/frame_filter.py`, or add
`--no-filter`.

## Two versions: Fast and Regular
Both versions look at the **whole game** in the first pass, so quiet plays are never
skipped entirely. They differ in how closely:
- **Regular:** a frame every 4 seconds, 4 frames per image. Roughly 500 images for
  Claude per full game. Most detail.
- **Fast:** a frame every 8 seconds, 9 frames per image. Roughly 80-120 images per
  full game. Best for full games on a Pro plan. Each frame is smaller, so the ball and
  shirt numbers are harder to read, and very quick plays between frames can be missed.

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

More focus areas means more images. Each close look in fast mode is one image
(9 frames, 2 seconds apart, 12 seconds before to 5 seconds after).

In the app pick the version, the focus areas and your own times, then click **Whole
game**. Once the first pass is logged, click **Build close looks (pass 2)**. By hand:
```
python -m src.extract --game GAME_ID --mode fast     # or --mode regular
python -m src.moment_finder --game GAME_ID          # see what pass 2 will look at
python -m src.extract --game GAME_ID --pass 2       # uses pass 1's version
```
Batches are saved one at a time, so if usage runs low you can stop and the next
session picks up where you left off.

After logging: extract key moments with `python -m src.extract --game GAME_ID --pass 2`
and log them too. Reports show up in the app, or write markdown with `python -m src.report`.

## How it works
| Step | File | What it does |
|---|---|---|
| Extract | `src/extract.py` | Pass 1: a frame every 4s in 2x2 grids (fast mode: every 8s, 3x3). Pass 2: a closer look at key moments |
| Key moments | `src/moment_finder.py` | Picks pass 2 moments: goals, your own times, focus areas, and in fast mode crowd noise and replays |
| Filter | `src/frame_filter.py` | Drops close-ups/replays and thins quiet play before grids are built, so Claude looks at fewer images |
| Analyze | `src/analyzer.py` | Turns what's seen in each frame into a log entry (Claude Code now, Claude API later) |
| Stats | `src/aggregate.py` | Possession, heat maps, shapes, shots, goals by position, turnovers |
| Insights | `src/insights.py` | Strengths, weaknesses, counters, and the game plan |
| Visuals | `src/visualize.py` | Field drawings and charts |
| Reports | `src/report.py` | Markdown reports + PNGs in `reports/` |
| Interface | `app.py` | Streamlit page with team tabs, game plan and progress |
