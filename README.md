# Sportive Scout

Soccer film analysis: upload your team's game and your opponent's game, get heat maps,
formations, shot maps, strengths and weaknesses for both teams, and a game plan for
the matchup.

## Setup (once)
Needs Python 3 and ffmpeg (`brew install ffmpeg`).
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
1. Drop in the video (or pick one you copied into `film/`; best for files over 4 GB).
2. Say whether it's your team or the opponent, type the team names, and pick each
   team's shirt and shorts colors.
3. Pick which side of the screen they attack in the 1st half, and the kickoff time.
4. Click **Save game**, then **Quick test: first 5 minutes** (or **Whole game**).
5. In Claude Code, say "log the next batch for GAME_ID" (the app shows the exact line).
Do this once for your team's video and once for the opponent's.

**By hand:** put the videos in `film/`, fill in `games.yaml` (team names, kit colors,
attacking direction, kickoff and 2nd-half start times, goal times), then run
`python -m src.extract --game GAME_ID --minutes 5` and look at the grids in
`frames/GAME_ID/pass1/`.

**Check the frame filter:** open `frames/GAME_ID/pass1/skipped_preview.jpg`. It shows
frames the filter dropped (close-ups, replays, quiet play). If you see live wide play in
it, the filter is too strict: lower `MIN_GRASS_SHARE` in `src/frame_filter.py`, or add
`--no-filter`.

## Full games on a Pro plan (fast mode)
A whole game in the normal ("Detailed") mode is roughly 500 images for Claude, which
is too many for Pro usage limits. **Fast mode** cuts that to roughly 80-100:
- Pass 1 takes a frame every **8 seconds** (not 4) and puts **9 frames** in each image
  (3x3 instead of 2x2). Close-ups, replays and quiet play are still skipped.
- Pass 2 finds key moments from the game's **sound**: when the crowd roars or the
  commentator gets loud, something probably happened (shot, save, goal). Each loud
  moment, plus every goal in games.yaml and every shot logged in Pass 1, gets one
  image: 9 frames, 2 seconds apart, from 12 seconds before to 5 seconds after.

In the app pick **Fast: best for full games** before clicking **Whole game**. By hand:
```
python -m src.extract --game GAME_ID --mode fast     # Pass 1
python -m src.moment_finder --game GAME_ID          # optional: see the loud moments
python -m src.extract --game GAME_ID --pass 2       # Pass 2 (uses Pass 1's mode)
```
Logging works the same way ("log the next batch for GAME_ID"). Batches in fast mode
are 10 images, so each one is a good stopping point if usage runs low: progress is
saved after every batch and the next session picks up where you stopped.

What fast mode gives up: each frame is smaller (the ball and shirt numbers are harder
to read) and quick events between frames can be missed. Possession, heat maps and
shape still come out fine because they're about where play is most of the time.
Sound only helps if the video has the original crowd/commentary sound (not music).

After logging: extract key moments with `python -m src.extract --game GAME_ID --pass 2`
and log them too. Reports show up in the app, or write markdown with `python -m src.report`.

## How it works
| Step | File | What it does |
|---|---|---|
| Extract | `src/extract.py` | Pass 1: a frame every 4s in 2x2 grids (fast mode: every 8s, 3x3). Pass 2: a closer look around goals, shots and (fast mode) loud moments |
| Key moments | `src/moment_finder.py` | Finds crowd roars in the sound, so fast mode knows where shots and goals probably are |
| Filter | `src/frame_filter.py` | Drops close-ups/replays and thins quiet play before grids are built, so Claude looks at fewer images |
| Analyze | `src/analyzer.py` | Turns what's seen in each frame into a log entry (Claude Code now, Claude API later) |
| Stats | `src/aggregate.py` | Possession, heat maps, shapes, shots, goals by position, turnovers |
| Insights | `src/insights.py` | Strengths, weaknesses, counters, and the game plan |
| Visuals | `src/visualize.py` | Field drawings and charts |
| Reports | `src/report.py` | Markdown reports + PNGs in `reports/` |
| Interface | `app.py` | Streamlit page with team tabs, game plan and progress |
