# Sportive Scout

Pick a soccer game film. Sportive Scout finds the players and the ball, and gives you
both teams' shapes, heat maps, strengths and weaknesses, and a game plan with the film
times behind it. It runs on your own computer, for free.

## Start it
Install Python from [python.org](https://www.python.org/downloads/), then double-click
**Start Sportive Scout (Mac).command** or **Start Sportive Scout (Windows).bat**. The
first start sets everything up inside this folder; after that it opens in seconds.
[COACH_GUIDE.md](COACH_GUIDE.md) walks through it in plain language.

By hand (Python 3.10 to 3.14):
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt   # requirements.txt alone if you won't run the tests
python app.py                         # opens http://localhost:8501
python -m pytest                      # the tests
```

## What's on the site
| Page | What it does |
|---|---|
| Films | Every film you added, and the two teams of the next game |
| Add a film | Pick the film, the shirts, kickoff and halftime on real stills, the goals |
| A film | Progress, a check picture with a box around every player, fix or delete |
| Mark moments | Play the film, check the goals it found, watch every time players were near a goal, mark shots, corners and free kicks |
| Report | Three takeaways and a drill, the story of the game, a page per team, the game plan, a PDF to print |
| Ask | Ask about either team in your own words. Free answers for the common questions, or Claude with your key |
| Sample | The same report with made-up teams |
| Settings | The optional Anthropic key |

Films are read where they are. Nothing is uploaded, and only your computer can open the
site. One film of two teams gives both of them a report.

## Asking questions
After a film is analyzed, the report has an **Ask** page. Answers link to the moments on film
that back them up, and say so when the film can't tell. Chats are saved in `chats/` on your computer.
- **Free:** rules in `src/ask/builtin.py` answer the common questions (pressing, who to mark,
  strengths, weaknesses, formations, set pieces, goals, drills). One question at a time.
- **With an Anthropic key and the box ticked:** Claude looks up what it needs in the report's facts
  (`src/ask/agent.py`), remembers the conversation and can draw drills. It gets text only, never
  film, and stops before $0.50 a question. Not yet tried with a real key.

## How the app watches a game (free, on your computer)
- **Players and ball:** YOLOX-S, a free object-finder model (Apache 2.0 license), run
  with onnxruntime. Downloaded once (35 MB) into `models/`.
- **Which team:** each player's shirt color, grouped over the whole game and matched to
  the kit colors you picked.
- **Where on the pitch:** the app learns where the camera stands, then lays a drawing of
  a soccer pitch over the painted lines in every picture. Pictures it can't line up are
  skipped. Films without readable lines use a rougher way (how much the pitch leans).
- **Lost balls and presses:** it makes a note of likely ones to look at closer, but on film
  too few were real, so they stay out of the report unless you or Claude saw them.
- **Can't see:** shots, crosses, set pieces, shirt numbers. Goals are found from
  the kickoff that follows each one (11 of 12 on two high school films, none wrong; the 12th it asks about) and wait for your yes
  or no. The rest comes from what you mark on film, or the optional Claude close look.

How accurate, checked on one full high school game (U-High vs George Washington, an
automatic camera in 1080p) and two 30-second pro clips:
- **Players on the pitch:** the painted lines could be followed in 743 of 761 moments.
  In the moments checked by eye, the drawn pitch sat within about 2 m of the real lines.
- **Teams:** about 95 in 100 boxes looked right. Mistakes are mostly shirts in deep shade.
- **Formation:** each team's 10 average spots, compared with the formations teams play. If
  none is close, the report says so instead of picking one.
- **The ball:** found in about 1 in 4 moments on this film (more on close-up film), and
  clearly with one team in about 1 in 6. Possession comes from those
  moments only. The "All the time" heat map fills the gaps with where the camera points,
  usually within about 10 m of the ball.
- Other cameras, fields and kits are less tested, so look at the check picture first.

**Command line:** `python -m src.auto_analysis --game GAME_ID --mode fast` (add
`--minutes 5` for a test).

**By hand:** put the videos in `film/` (or set `file:` to the video's full path), fill in `games.yaml` (team names, kit colors,
attacking direction, kickoff and 2nd-half start times, goal times), then run
`python -m src.auto_analysis --game GAME_ID --minutes 5`.

**Older way (still works):** `python -m src.extract --game GAME_ID` makes frame grids
that Claude Code can log by hand (see CLAUDE.md). The frame filter's dropped frames are
in `frames/GAME_ID/pass1/skipped_preview.jpg`.

## The coach packet (PDF)
Printable pages: the summary and drill, the story of each game, the game plan, and a page for each team.
Click **Print packet** in the report, or run `python -m src.coach_pdf` (`--sample` for
the made-up teams).

## Landing page
`docs/` is the app's own front page as a plain website, made by `python -m src.web.export`
(run it again after changing the front page). To put it online
for free: on GitHub, **Settings → Pages → Build and deployment → Deploy from a branch**,
pick `main` and `/docs`, then **Save**. It appears at
`https://seidanrowe-cmyk.github.io/Sportive-Scout/` a minute later.

## How closely it looks
Every version watches the **whole game**:
- **Close (the default):** every 2 seconds. Over an hour for a full game on a 4-core computer.
  On two full games it found 11 of 12 goals by itself and nothing that wasn't a goal. On the
  second game it only got 3 of 6 until we fixed what it missed, so always type the final score.
- **Fast:** every 8 seconds, about 20 minutes. Found 5 of the 6. Looking closer later keeps
  what was already watched.
- **Regular:** every 4 seconds, for the command line (`--mode regular`).

### What gets a closer look (pass 2)
After the first pass, some moments get a slower, closer look. The coach decides most
of them (in games.yaml):
| Source | Version | What it is |
|---|---|---|
| Goals | both | Goal times typed in or marked, and likely goals found from kickoffs |
| Your own times (`must_see`) | both | Any play you want, flashy or not, e.g. `12:30, 55:10` |
| Focus areas (`focus`) | both | Every logged event of that kind: shots (default), set pieces, turnovers, pressing, counters, crosses/long balls |
| Crowd noise (`use_sound`) | fast | Loud spikes in the sound. Skipped by itself if the film has no sound or is muted; turn it off for film with music over it |
| Replays | fast | A long run of close-ups/replays right after live play usually means the broadcast is replaying something. Works with no sound |

The close look needs an API key. You pick how much Claude sees, and the app stops at the
price it shows first: key moments (at most $3.44 a game), every time players are near a goal
(at most $11.18), or the whole game (at most $17.20). Prices are worked out for Claude Opus 5.5.

## How it works
| Step | File | What it does |
|---|---|---|
| Extract | `src/extract.py` | Pass 1: a frame every 4s in 2x2 grids (fast mode: every 8s, 3x3). Pass 2: a closer look at key moments |
| Key moments | `src/moment_finder.py` | Picks pass 2 moments: goals, your own times, focus areas, and in fast mode crowd noise and replays |
| Filter | `src/frame_filter.py` | Drops close-ups/replays and thins quiet play before grids are built, so Claude looks at fewer images |
| Watch (free) | `src/auto_analysis.py`, `src/tracking.py`, `src/detector.py`, `src/pitch.py`, `src/teams.py` | The Analyze button: players, ball, teams, pitch positions, turnovers, presses -> the log |
| Close look (optional) | `src/claude_api.py` | Sends key-moment grids to Claude with your API key: shots, crosses, set pieces |
| Log format | `src/analyzer.py` | Checks each log entry and flips screen positions to team-relative ones |
| Marked moments | `src/moments.py` | What the coach marked on film, and goals found from the kickoff that follows |
| Game story | `src/story.py` | Score, goals one by one, which way it went, every chance and set piece |
| Stats | `src/aggregate.py` | Possession, heat maps, shapes, shots, goals by position, turnovers |
| Insights | `src/insights.py` | Strengths, weaknesses, counters, and the game plan |
| Visuals | `src/visualize.py` | Field drawings and charts |
| Reports | `src/report.py` | Markdown reports + PNGs in `reports/` |
| Coach packet | `src/coach_pdf.py` | One PDF to print or send: summary, game plan, a scouting page per team (`python -m src.coach_pdf`) |
| Website | `app.py`, `src/web/` | `app.py` starts it; `server.py` has the pages, `templates/` and `static/` the looks |
| Background work | `src/jobs.py` | One film at a time in its own thread: progress, stop, carry on |
