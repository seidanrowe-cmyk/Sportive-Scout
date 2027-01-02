# Sportive Scout — Project Guide for Claude Code

## What this is
A personal soccer film analysis tool. The user (a high school student) wants to analyze
his own team's game film and an opponent's film, then get a scouting report and a
matchup game plan: formations, tendencies, strengths, weaknesses, standout players,
and heat maps. Until the user has their own team's film, testing uses pro matches
(Champions League, World Cup) — pick two teams, one video of each.

The goal is depth coaches can't get from just watching film: ball heat maps (overall,
in possession, out of possession), formation in and out of possession (dots with
position labels, no player numbers needed), shot maps, which positions scored the goals,
then strengths/weaknesses for both teams and how to counter each strength and exploit
each weakness.

Later this code will become a paid web app for coaches (Next.js on Vercel + a Python
worker using the Claude API). So keep the code clean and modular, and keep the
"analysis" step separate from everything else so it can be swapped out later.

The user is learning. After each stage, explain in plain language what you built,
how to run it, and what to check. Avoid unexplained jargon.

## How games get analyzed (inside the app, no copy-paste)
Coaches have no Claude Code or VS Code, so the app analyzes games itself
(user's choice, Dec 2026: "Free tracking + optional API key"):
- **Free, default:** Save and analyze runs (as a background job, `src/jobs.py`) `src/auto_analysis.py`: YOLOX-S
  (Apache 2.0, ONNX via onnxruntime, downloaded to models/) finds players and the
  ball, `src/ball.py` looks again for a small ball alone on the grass;
  `src/teams.py` splits teams by shirt color; `src/camera.py` maps screen to pitch by
  laying a drawing of the pitch over the painted lines (`src/pitch.py` is the rougher
  fallback for films whose lines can't be followed);
  `src/tracking.py` writes log entries + turnovers/presses. No shots: those come
  from moments the coach marks or the optional close look.
- Goals are found from restarts (`moments.find_goals`): both teams in their own halves =
  kickoff, and the end the game was at just before = who scored. Saved as `likely_goal`
  events, shown as likely until the coach says yes or no on the Mark moments page. Weaker
  finds are `maybe_goal`: only asked about when the typed score says that team is short, never
  in the report. Every wide moment keeps everybody seen (`stood` in the log), because one team
  is often only partly in view. Every 2 s: U-High film 6 of 6; Lemont film 5 of 6 plus the
  sixth asked about; no false ones on either. First try on Lemont, before the fix it led to,
  was 3 of 6, so expect a new film to land between. Same field both times. Always ask for the
  final score: a goal right before a half ends has no kickoff to find.
- Nothing may depend on hints (user, Jan 2027): every film gets whole-game coverage from the
  start. `moments.near_goal` lists every stretch with players in a penalty area (about half
  the game; held all 12 goals, 21 corners, 17 free kicks and 13 of 14 other shots on the two films); the Mark
  moments page plays them one after another, and "near" above sends them to Claude. Goals
  known (typed, found from kickoffs, seen by Claude; `moments.unchecked_goals`) are compared
  with the typed score, and a report missing any says so (`moments.against_score`).
- Camera: where it stands is learned once per film (`camera.learn`, about a minute),
  then each picture gets a view (pan, tilt, zoom, roll). Saved in
  frames/GAME_ID/tracking/camera.json. A picture that can't be lined up is skipped,
  never guessed.
- Teams (user, Dec 2026: every player must get the right box): shirts in shadow are
  brightened by how dark the grass beside them is, the coach's two kit colors pick the
  two team groups (`teams.find_anchors`), shirt colors are
  grouped, shades of one kit (sun/shadow) are joined (`teams.join_shades`), and a
  frame may hold at most 3 "odd" shirts (`MAX_ODD_PER_FRAME`); the rest join the
  nearest team. Odd shirt near a goal end = that end's goalkeeper, else referee.
  People outside the touchlines (bench, stewards) are left out
  (`tracking.clean_observations`). Someone alone in front of the goal is the keeper
  (`tracking._name_keeper`). Check picture: blue = analyzed
  team, red = other, yellow = referees, GK tag, white circle = ball.
- Formations: `tracking.steady_shapes` finds each team's 10 jobs over the whole film and
  compares their average spots with `FORMATIONS`; nothing close = no shape (never guess).
  Tracked presses and turnovers are hints for the close look only (`aggregate.HINTS`):
  on film 1 in 6 presses and about half the turnovers were real, so they never reach the
  report. Possession findings
  must beat luck (`insights.possession_lead`) and need the ball clearly seen in 40% of moments.
- **Optional:** with an Anthropic API key (Settings page, saved in git-ignored
  local_settings.yaml, or env/secrets `ANTHROPIC_API_KEY`), `src/claude_api.py`
  `ApiAnalyzer` sends Pass 2 key-moment grids to Claude (claude-opus-5-5) and the
  answers are saved like any log. One click does both: Analyze runs the tracking,
  then (if a key is set and the box is ticked) Claude, with one progress bar. The
  coach picks how much Claude sees (`auto_analysis.WATCH`: key moments $3.44, every stretch
  near a goal $11.18, whole game $17.20; these are caps). The price shows by the button and
  send_close_looks never goes over it, by its estimate or by real spending. Not yet tried
  with a real key; unchanged moments reuse saved answers (never paid twice).
- **The Ask page** (user, Jan 2027: coaches type questions after analysis): `src/ask/`. Free rules
  by default; with the key AND the tick, Claude (claude-opus-5-6) looks things up with tools over
  `facts.Facts` and can draw drills. Text only. `agent.MAX_PRICE` is a hard stop per question.
  Both kinds say what wasn't measured (presses, shirts) and may only point at real moments:
  marks like [1@46:55] that aren't in the facts never become buttons. Not yet tried with a real key.
- Never call the API without the key the coach typed, and never send film anywhere
  else.
- `ManualClaudeCodeAnalyzer` (Claude Code logging grids by hand, below) still works
  for development.

## Folder structure
```
Sportive-Scout/
  CLAUDE.md, README.md, requirements.txt, packages.txt (ffmpeg for Codespaces)
  app.py                # starts the website and opens the browser (python app.py)
  games.yaml            # matchup + info about each game (user fills this in)
  film/                 # raw videos (git-ignored)
  frames/               # extracted frames and grids (git-ignored)
  logs/                 # JSON moment logs + progress files
  reports/              # markdown reports + PNGs
  sample/               # FAKE demo games (games.yaml committed; logs/reports generated)
  src/
    moments.py          # marked moments (goals, shots, corners...) + goals found from kickoffs
    story.py            # one game told in order, for "The game" page and the PDF
    config.py           # loads games.yaml, video time <-> half / game minute
    extract.py          # Pass 1 + Pass 2. --mode regular (every 4s, 2x2 grids) or
                        #   --mode fast (full games: every 8s, 3x3 grids)
    moment_finder.py    # picks Pass 2 moments: goals, coach times, focus areas,
                        #   and in fast mode crowd noise + replays
    frame_filter.py     # drops close-ups/replays, thins quiet play (fewer images)
    analyzer.py         # analysis interface + log/progress files
  auto_analysis.py    # the Analyze button: video -> log (free tracking), close-look steps
  tracking.py         # one frame's measurements -> log entry; turnovers, presses
  detector.py         # YOLOX-S player/ball finder (onnxruntime, 6 tiles per frame)
  camera.py           # where the camera stands and looks, from the painted lines
  ball.py             # second look for a ball only a few pixels wide
  pitch.py            # grass, and the rougher screen -> pitch fallback
  teams.py            # teams by shirt color (k-means, matched to kit colors)
  claude_api.py       # optional: ApiAnalyzer, key-moment grids -> Claude
    aggregate.py        # logs -> team stats ("profiles")
    visualize.py        # field drawings: formation, heat maps, shot maps, charts
    insights.py         # strengths, weaknesses, counters, game plan matching
    report.py           # markdown reports + PNGs
    fonts/              # the website's fonts as TTF, for the PDF (OFL)
    coach_pdf.py        # the coach packet PDF (summary, plan, both teams), matplotlib only
    sample_data.py      # generates the fake demo logs
    jobs.py             # background analysis: one film at a time, progress, stop
    ask/                # the Ask page: facts.py, builtin.py (free), agent.py (Claude), drills.py, chat.py
    web/                # the website (Flask, no build step)
      server.py         #   every page and route, localhost-only safety checks
      forms.py          #   the Add a film form: read, check, turn into a games.yaml entry
      report_view.py    #   what each report page shows
      pitch_svg.py      #   pitch diagrams as SVG
      film.py           #   film in pieces (ranges) and single stills
      export.py         #   front page -> docs/ for GitHub Pages
      templates/ static/  # HTML, CSS, JS, fonts (Archivo, Instrument Sans), scrollcraft.js
    games_store.py      # games.yaml: add, change, delete games, pick the matchup
    file_picker.py      # Browse button: the computer's own file window (tkinter)
    drive_link.py       # Google Drive share link -> download into film/ (gdown)
    ffmpeg_tools.py     # finds ffmpeg: the computer's own, else the bundled imageio-ffmpeg
    video_check.py      # is the video readable? plain-words reason if not (ffmpeg, broken download)
  local_settings.yaml   # last Browse folder, saved API key, on this computer (git-ignored)
  models/               # downloaded YOLOX-S model (git-ignored)
  docs/                 # landing page, written by `python -m src.web.export`; served by GitHub Pages
```

## games.yaml
Usually written by the app's "Add a film" page; can still be edited by hand. Saving keeps a games.yaml.bak copy.
`matchup: {our_team, opponent}` = the game being prepared for. Then one entry per video:
`id`, `file` (a name in film/, or a full path to the video wherever it lives,
such as a Google Drive folder; read in place via `config.video_path`), `team_analyzed` (us/opponent), `analyzed_team_name`, `other_team_name`,
`kit_colors`, `attacking_direction` (screen side in the 1st half), `kickoff_time`,
`first_half_end`, `second_half_start`, `game_end` (video times), `final_score`,
`goal_times` (list of `{time, team, position, how}`), `playoff`,
`opponent_strength` (weaker/similar/stronger), `notes`.
Marked on film (the Mark moments page writes these): `moments` (list of `{time, team, type,
outcome, how, side, position, shirt, spot, note}`, see `src/moments.py`), the same extra
details on `goal_times`, `all_shots_marked` (true = count shots in the report) and
`not_goals` (times of found goals the coach turned down). Marked moments win over tracking.
Pass 2 choices (optional): `focus` (list of shots, set_pieces, turnovers, pressing,
counters, crosses_long_balls; default [shots]), `must_see` (video times the coach always
wants a close look at), `use_sound` (fast mode crowd-noise moments, default true).

## Logging a batch by hand (older way, for development)
1. `python -m src.analyzer next --game GAME_ID [--pass 2]` — lists the grids, cell
   timestamps, kit colors and attacking direction per half.
2. Look at each grid image. Each cell is labeled `video time | half game-minute`.
3. Write a JSON list (one entry per frame) to a scratch file, in SCREEN coordinates —
   the code flips to team-relative coordinates itself. Format is in the
   `src/analyzer.py` docstring: `timestamp`, `view` (wide/close/replay/other),
   `possession`, `ball_screen` [col 1-6 left->right, row 1-4 top->bottom],
   optional `ball_xy_screen` [0-100, 0-100], shapes + blocks, `events`, `players`,
   `confidence`, `note`.
   - Log each event ONCE, on the frame where it happens.
   - Shots: `{"type": "shot", "team", "outcome": goal|on_target|off_target|blocked,
     "position", "build_up": wide|central|counter|set_piece|long_ball|press}`.
   - Turnovers: `team` = the team that LOST the ball. Required: saving stops if it is
     missing, because the frame often already shows the other team on the ball.
   - If `team` is left out of other events: press / tackle / interception / clearance /
     block / foul go to the team WITHOUT the ball; everything else to the team with it.
   - Optional player positions (for real formation drawings): on some wide frames
     (about 1 in 5 is enough), add `analyzed_team_positions` (and optionally
     `other_team_positions`) = list of `{"pos": "LB", "xy_screen": [x, y]}`, 0-100 on
     screen. Use LCB/RCB style labels when you can; repeated labels are numbered from
     the team's left. Each position needs 3+ frames before it is drawn, and 6+ drawn
     positions are needed, otherwise the formation falls back to a template.
   - Set pieces: `{"type": "set_piece", "subtype": corner|free_kick|throw_in|penalty}`.
4. `python -m src.analyzer save --game GAME_ID --batch N --input FILE [--pass 2]`.
   - Some cells stand for more time than others (quiet play is sampled every 8s).
     The code handles that through `weight` in the manifest; log frames the same way.
   - Fast-mode grids are 3x3 (9 cells, smaller). Log every cell the same way; if the
     ball is too small to place, leave `ball_screen` out and lower `confidence`.
     Never guess a shirt number you can't read.
5. After Pass 1, run `python -m src.extract --game GAME_ID --pass 2` and log the key moments.

## Tests
`python -m pytest` runs the automated tests in `tests/` (stats, game-plan rules,
coordinate flips, event teams, formation drawing). Run them after every change.

## Build status
All stages built. Tested start to finish through the website on two full high school
games on one field (Lemont vs Hinsdale South, and U-High vs George Washington, Hudl auto-tracking camera, 1080p, 2 h 39 min film) and on
two 30-second pro clips. Numbers marked GUESS are tuned on those films only: check them
on other fields, cameras and kits. Known limits: a small ball is only seen in some of the
moments (the camera's aim stands in for it), shirts in deep shadow can land on the wrong
team, and shots can't be seen without goal times or the optional close look.

## The website
- Looks: daylight canvas, ink text, pitch green, bib yellow only as a mark. CSS variables
  are at the top of `static/site.css`. No build step, no outside requests, no emoji.
- One film gives BOTH teams a report (`aggregate.mirror_game`). Never show "0 shots" when
  nobody counted them (`shots_counted`).
- Pages must work with plain forms; `site.js` / `form.js` only add to them.
- Writes need same-origin requests to localhost (`server._safety`). Keep it that way.

## Ground rules
- Never invent things that can't be seen. If unsure, say so and lower confidence.
- Keep functions small and commented so the code is easy to reuse later.
- Commit to git after each working stage with a clear message.
