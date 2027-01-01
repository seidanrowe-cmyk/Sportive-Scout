"""Analysis interface: turns grid images into moment log entries.

Right now the "analyzer" is Claude Code itself: it looks at a batch of grids,
writes what it sees to a JSON file, and `ManualClaudeCodeAnalyzer` reads that
file. Later an `ApiAnalyzer` (Claude Haiku / Sonnet) can implement the same
`analyze_batch` method and nothing else has to change.

What the analyzer writes per frame (screen coordinates, as seen in the image):
    {
      "timestamp": "12:34",                  # from the cell label
      "view": "wide",                        # wide | close | replay | other
      "possession": "analyzed_team",         # analyzed_team | other_team | contested | dead_ball
      "ball_screen": [col, row],             # 6x4 grid on screen: col 1-6 left->right,
                                             #   row 1-4 top (far touchline) -> bottom
      "ball_xy_screen": [x, y],              # optional, 0-100 on screen, for shot spots
      "analyzed_team_shape": "4-3-3",
      "analyzed_team_block": "mid",          # low | mid | high
      "other_team_shape": "4-4-2",
      "other_team_block": "low",
      "events": ["press", {"type": "shot", "team": "analyzed_team",
                           "outcome": "on_target", "position": "ST",
                           "build_up": "wide"}],
      "players": ["10"],
      "analyzed_team_positions": [           # optional: where each player stands,
          {"pos": "LB", "xy_screen": [30, 20]},  #   0-100 on screen, position label only
          {"pos": "CB", "xy_screen": [25, 40]}],
      "other_team_positions": [...],         # optional, same format
      "confidence": 0.6,
      "note": "..."
    }
The code flips screen positions into "relative to the analyzed team" so that
zone 6 / x=100 is always the end they attack, in both halves. Player positions
are stored relative to THEIR OWN team (x=100 = the goal that team attacks), so
both teams' formations can be drawn the same way.

Which team an event belongs to, when `team` is left out:
  - turnover: there is no safe guess (the frame often shows the team that WON
    the ball in possession), so `team` is required and saving stops without it.
  - press, tackle, interception, clearance, block, foul: the team WITHOUT the ball.
  - everything else (shot, cross, long_ball, counter, ...): the team with the ball.
  - if possession is contested or a dead ball, the team stays unknown (None).

Usage:
    python -m src.analyzer status --game GAME_ID
    python -m src.analyzer next   --game GAME_ID [--pass 2]
    python -m src.analyzer save   --game GAME_ID --batch 3 --input entries.json [--pass 2]
"""
import argparse
import json
from abc import ABC, abstractmethod

from src import config

VIEWS = {"wide", "close", "replay", "other"}
POSSESSION = {"analyzed_team", "other_team", "contested", "dead_ball"}
BLOCKS = {"low", "mid", "high"}
TEAMS = {"analyzed_team", "other_team"}
OTHER = {"analyzed_team": "other_team", "other_team": "analyzed_team"}

# Events done by the team that does NOT have the ball.
DEFENDING_EVENTS = {"press", "tackle", "interception", "clearance", "block", "foul"}
# Events where the frame's possession does not tell us the team: must be given.
TEAM_REQUIRED = {"turnover"}


# ---------- the interface ----------

class Analyzer(ABC):
    """Anything that can look at one batch of grids and describe each frame."""

    @abstractmethod
    def analyze_batch(self, game, pass_no, batch):
        """Return a list of raw entries (format in the module docstring)."""


class ManualClaudeCodeAnalyzer(Analyzer):
    """Reads entries that Claude Code wrote by hand after viewing the grids."""

    def __init__(self, input_path):
        self.input_path = input_path

    def analyze_batch(self, game, pass_no, batch):
        with open(self.input_path, encoding="utf-8") as f:
            return json.load(f)


# ---------- turning raw entries into log entries ----------

def to_relative_zone(col, row, direction):
    """Screen zone -> zone relative to the analyzed team (6 = their attacking end)."""
    if direction == "right":
        return [col, row]
    return [7 - col, 5 - row]


def to_relative_xy(x, y, direction):
    """Screen 0-100 position -> relative position (x=100 is their attacking goal)."""
    if direction == "right":
        return [x, y]
    return [100 - x, 100 - y]


def guess_event_team(event_type, possession):
    """Best guess for which team did an event when the log left `team` out.

    Returns "analyzed_team", "other_team" or None (unknown).
    Raises ValueError for events that cannot be guessed (see module docstring).
    """
    if event_type in TEAM_REQUIRED:
        raise ValueError(f'"{event_type}" needs a "team" (the team that LOST the ball)')
    if possession not in TEAMS:
        return None
    if event_type in DEFENDING_EVENTS:
        return OTHER[possession]
    return possession


def normalize_event(event, possession, direction):
    """Events can be plain strings ("press") or dicts; always return a dict."""
    if isinstance(event, str):
        event = {"type": event}
    event = dict(event)
    event["type"] = event["type"].strip().lower()
    if event.get("team") not in TEAMS:
        event["team"] = guess_event_team(event["type"], possession)
    if event.get("xy_screen"):
        event["xy"] = to_relative_xy(*event.pop("xy_screen"), direction)
    return event


def normalize_positions(raw_positions, direction, ts):
    """[{"pos", "xy_screen"}] -> [{"pos", "xy"}] relative to that player's team.

    `direction` is the screen side THIS team attacks. Labels are upper-cased;
    entries without a label or a valid 0-100 spot raise a clear error.
    """
    out = []
    for p in raw_positions or []:
        label = str(p.get("pos", "")).strip().upper()
        xy = p.get("xy_screen")
        if not label or not xy or len(xy) != 2:
            raise ValueError(f'{ts}: each player position needs "pos" and "xy_screen" [x, y]')
        x, y = (float(v) for v in xy)
        if not (0 <= x <= 100 and 0 <= y <= 100):
            raise ValueError(f"{ts}: xy_screen values must be 0-100")
        out.append({"pos": label, "xy": to_relative_xy(x, y, direction)})
    return out


def normalize_entry(raw, game, pass_no, batch_no, cells_by_time):
    """Validate one raw entry and convert it into the stored log format."""
    ts = raw["timestamp"]
    if ts not in cells_by_time:
        raise ValueError(f"timestamp {ts} is not a frame in this batch")
    cell = cells_by_time[ts]
    direction = config.attacking_direction(game, cell["half"] or 1)

    view = raw.get("view", "wide")
    possession = raw.get("possession", "contested")
    if view not in VIEWS:
        raise ValueError(f"{ts}: view must be one of {sorted(VIEWS)}")
    if possession not in POSSESSION:
        raise ValueError(f"{ts}: possession must be one of {sorted(POSSESSION)}")

    try:
        events = [normalize_event(e, possession, direction) for e in raw.get("events", [])]
    except ValueError as err:
        raise ValueError(f"{ts}: {err}") from None
    other_direction = "left" if direction == "right" else "right"

    zone = None
    if raw.get("ball_screen"):
        col, row = raw["ball_screen"]
        if not (1 <= col <= 6 and 1 <= row <= 4):
            raise ValueError(f"{ts}: ball_screen must be [1-6, 1-4]")
        zone = to_relative_zone(col, row, direction)
    xy = to_relative_xy(*raw["ball_xy_screen"], direction) if raw.get("ball_xy_screen") else None

    return {
        "timestamp": ts,
        "video_seconds": cell["video_seconds"],
        "half": cell["half"],
        "game_minute": cell["game_minute"],
        # Set by the frame filter: how many 4s frames this one stands for, and how
        # much video time it covers (older manifests don't have these).
        "weight": cell.get("weight", 1),
        "covers_seconds": cell.get("covers_seconds"),
        "source": f"pass{pass_no}",
        "batch": batch_no,
        "view": view,
        "possession": possession,
        "ball_zone": zone,
        "ball_xy": xy,
        "analyzed_team_shape": raw.get("analyzed_team_shape"),
        "analyzed_team_block": _block(raw.get("analyzed_team_block")),
        "other_team_shape": raw.get("other_team_shape"),
        "other_team_block": _block(raw.get("other_team_block")),
        "events": events,
        "players": [str(p) for p in raw.get("players", [])],
        "analyzed_team_positions": normalize_positions(
            raw.get("analyzed_team_positions"), direction, ts),
        "other_team_positions": normalize_positions(
            raw.get("other_team_positions"), other_direction, ts),
        "confidence": max(0.0, min(1.0, float(raw.get("confidence", 0.5)))),
        "note": raw.get("note", ""),
    }


def _block(value):
    return value if value in BLOCKS else None


# ---------- files: manifest, log, progress ----------

def load_manifest(game_id, pass_no):
    path = config.FRAMES_DIR / game_id / f"pass{pass_no}" / "manifest.json"
    if not path.exists():
        raise SystemExit(f"No frames yet. Run: python -m src.extract --game {game_id}"
                         + (" --pass 2" if pass_no == 2 else ""))
    return json.loads(path.read_text(encoding="utf-8"))


def log_path(game_id, logs_dir=None):
    logs_dir = logs_dir or config.LOGS_DIR          # looked up now, so tests can point it elsewhere
    return logs_dir / f"{game_id}.json"


def progress_path(game_id, logs_dir=None):
    logs_dir = logs_dir or config.LOGS_DIR
    return logs_dir / f"{game_id}_progress.json"


def load_log(game_id, logs_dir=None):
    path = log_path(game_id, logs_dir)
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else []


def load_progress(game_id, logs_dir=None):
    path = progress_path(game_id, logs_dir)
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def save_batch(game, pass_no, batch_no, analyzer):
    """Run the analyzer on one batch, then save the log and progress files."""
    manifest = load_manifest(game["id"], pass_no)
    batch = next((b for b in manifest["batches"] if b["batch"] == batch_no), None)
    if batch is None:
        raise SystemExit(f"Batch {batch_no} does not exist for pass {pass_no}")
    cells = {c["timestamp"]: c for g in batch["grids"] for c in g["cells"]}

    raw_entries = analyzer.analyze_batch(game, pass_no, batch)
    entries = [normalize_entry(r, game, pass_no, batch_no, cells) for r in raw_entries]
    save_entries(game["id"], pass_no, batch_no, entries, len(manifest["batches"]))
    missing = len(cells) - len(entries)
    print(f"Saved {len(entries)} entries for pass {pass_no} batch {batch_no}"
          + (f" ({missing} frames not logged)" if missing else ""))
    return entries


def save_entries(game_id, pass_no, batch_no, entries, total_batches):
    """Write one batch's entries into the log (replacing that batch) and mark it done."""
    source = f"pass{pass_no}"
    log = [e for e in load_log(game_id)
           if not (e["source"] == source and e["batch"] == batch_no)]
    _write_log(game_id, log + entries)
    progress = load_progress(game_id)
    state = progress.setdefault(source, {"done_batches": []})
    state["total_batches"] = total_batches
    state["done_batches"] = sorted(set(state["done_batches"]) | {batch_no})
    progress_path(game_id).write_text(json.dumps(progress, indent=2))


def replace_pass_log(game_id, pass_no, entries, total_batches):
    """Replace a whole pass in the log at once (the automatic tracking does this)."""
    source = f"pass{pass_no}"
    log = [e for e in load_log(game_id) if e["source"] != source]
    _write_log(game_id, log + entries)
    progress = load_progress(game_id)
    progress[source] = {"total_batches": total_batches,
                        "done_batches": list(range(1, total_batches + 1))}
    progress_path(game_id).write_text(json.dumps(progress, indent=2))


def clear_progress(game_id, pass_no):
    """Forget which batches of a pass are done (its pictures were made again)."""
    progress = load_progress(game_id)
    progress.pop(f"pass{pass_no}", None)
    progress_path(game_id).write_text(json.dumps(progress, indent=2))


def _write_log(game_id, entries):
    config.LOGS_DIR.mkdir(exist_ok=True)
    log = sorted(entries, key=lambda e: (e["video_seconds"], e["source"]))
    log_path(game_id).write_text(json.dumps(log, indent=1))


def next_batch(game, pass_no):
    """The first batch not yet logged, or None when the pass is finished."""
    manifest = load_manifest(game["id"], pass_no)
    done = set(load_progress(game["id"]).get(f"pass{pass_no}", {}).get("done_batches", []))
    return next((b for b in manifest["batches"] if b["batch"] not in done), None)


# ---------- command line ----------

def print_status(game):
    progress = load_progress(game["id"])
    for pass_no in (1, 2):
        state = progress.get(f"pass{pass_no}")
        if state:
            print(f"Pass {pass_no}: {len(state['done_batches'])}/{state['total_batches']} batches")
        else:
            print(f"Pass {pass_no}: not started")


def print_next(game, pass_no):
    batch = next_batch(game, pass_no)
    if batch is None:
        print(f"Pass {pass_no} is finished for {game['id']}.")
        return
    kits = game["kit_colors"]
    print(f"Game: {game['id']}  ({game.get('analyzed_team_name')} vs {game.get('other_team_name')})")
    print(f"Analyzed team kit: {kits.get('analyzed_team')}   Other team kit: {kits.get('other_team')}")
    print(f"Analyzed team attacks: 1st half -> {config.attacking_direction(game, 1)}, "
          f"2nd half -> {config.attacking_direction(game, 2)}")
    print(f"Pass {pass_no}, batch {batch['batch']}:")
    for grid in batch["grids"]:
        stamps = ", ".join(f"{c['cell']} {c['timestamp']}" for c in grid["cells"])
        print(f"  {grid['grid']}  [{stamps}]")


def main():
    parser = argparse.ArgumentParser(description="Moment logging (analysis step).")
    parser.add_argument("command", choices=["status", "next", "save"])
    parser.add_argument("--game", required=True)
    parser.add_argument("--pass", dest="pass_no", type=int, default=1, choices=[1, 2])
    parser.add_argument("--batch", type=int)
    parser.add_argument("--input", help="JSON file of raw entries (for save)")
    parser.add_argument("--config", default=str(config.GAMES_FILE))
    args = parser.parse_args()
    game = config.get_game(config.load_config(args.config), args.game)

    if args.command == "status":
        print_status(game)
    elif args.command == "next":
        print_next(game, args.pass_no)
    else:
        if not (args.batch and args.input):
            raise SystemExit("save needs --batch and --input")
        save_batch(game, args.pass_no, args.batch, ManualClaudeCodeAnalyzer(args.input))


if __name__ == "__main__":
    main()
