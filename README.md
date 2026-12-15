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

After logging: extract key moments with `python -m src.extract --game GAME_ID --pass 2`
and log them too. Reports show up in the app, or write markdown with `python -m src.report`.

## How it works
| Step | File | What it does |
|---|---|---|
| Extract | `src/extract.py` | Pass 1: a frame every 4s in 2x2 grids. Pass 2: a frame every 1s around goals and shots |
| Filter | `src/frame_filter.py` | Drops close-ups/replays and thins quiet play before grids are built, so Claude looks at fewer images |
| Analyze | `src/analyzer.py` | Turns what's seen in each frame into a log entry (Claude Code now, Claude API later) |
| Stats | `src/aggregate.py` | Possession, heat maps, shapes, shots, goals by position, turnovers |
| Insights | `src/insights.py` | Strengths, weaknesses, counters, and the game plan |
| Visuals | `src/visualize.py` | Field drawings and charts |
| Reports | `src/report.py` | Markdown reports + PNGs in `reports/` |
| Interface | `app.py` | Streamlit page with team tabs, game plan and progress |
