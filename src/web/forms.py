"""The add / edit game form: read it, check it, and turn it into a games.yaml entry."""
from src import config, games_store

SWATCHES = [("white", "#f7f7f5"), ("black", "#1c1c1e"), ("gray", "#8a8d91"), ("navy", "#1f2a52"),
            ("dark blue", "#24408f"), ("light blue", "#7fb6e6"), ("red", "#c52a33"),
            ("maroon", "#6f1f2f"), ("orange", "#ee7a26"), ("yellow", "#f0d338"),
            ("gold", "#c9a03d"), ("green", "#278a4a"), ("purple", "#69378f"), ("pink", "#ee86b3")]
COLORS = [name for name, _ in SWATCHES]
POSITIONS = ["GK", "CB", "LB", "RB", "DM", "CM", "AM", "LW", "RW", "ST"]
HOW = [("wide", "From wide"), ("central", "Through the middle"), ("counter", "Counter"),
       ("set_piece", "Set piece"), ("long_ball", "Long ball"), ("press", "Won it high")]
LONG_FILM = 60 * 60          # a film longer than this has a halftime in it


def shirt(kit_text):
    """The swatch for a saved kit text ("red shirts, white shorts" -> "red")."""
    from src.teams import shirt_color_name
    name = shirt_color_name(kit_text)
    return {"blue": "dark blue", "sky blue": "light blue", "grey": "gray"}.get(name, name or "")


def blank(our_team=""):
    return {"file": "", "mine": "yes", "team": our_team, "other": "", "team_shirt": "",
            "other_shirt": "", "direction": "", "kickoff_time": "", "first_half_end": "",
            "second_half_start": "", "game_end": "", "final_score": "", "opponent_strength": "similar",
            "playoff": False, "notes": "", "goals": []}


def from_game(game):
    """A saved game -> form values, for editing."""
    kits = game.get("kit_colors") or {}
    return {"file": game.get("file", ""), "mine": "yes" if game.get("team_analyzed") == "us" else "no",
            "team": game.get("analyzed_team_name", ""), "other": game.get("other_team_name", ""),
            "team_shirt": shirt(kits.get("analyzed_team")), "other_shirt": shirt(kits.get("other_team")),
            "direction": game.get("attacking_direction", ""),
            "kickoff_time": str(game.get("kickoff_time") or ""),
            "first_half_end": str(game.get("first_half_end") or ""),
            "second_half_start": str(game.get("second_half_start") or ""),
            "game_end": str(game.get("game_end") or ""),
            "final_score": str(game.get("final_score") or ""),
            "opponent_strength": game.get("opponent_strength", "similar"),
            "playoff": bool(game.get("playoff")), "notes": game.get("notes") or "",
            "goals": [{"time": str(g.get("time") or ""), "team": g.get("team", "analyzed_team"),
                       "position": g.get("position") or "", "how": g.get("how") or ""}
                      for g in game.get("goal_times", [])]}


def read(form):
    """Browser form -> the same kind of values."""
    values = blank()
    for key in values:
        if key not in ("playoff", "goals"):
            values[key] = form.get(key, "").strip()
    values["playoff"] = form.get("playoff") == "on"
    rows = zip(form.getlist("goal_time"), form.getlist("goal_team"),
               form.getlist("goal_position"), form.getlist("goal_how"))
    values["goals"] = [{"time": t.strip(), "team": team, "position": pos, "how": how}
                       for t, team, pos, how in rows if t.strip()]
    return values


def seconds(text):
    """"12:30" -> 750.0; None when it isn't a time."""
    try:
        value = config.parse_time(text)
    except ValueError:
        return None
    return value if value is None or value >= 0 else None


def problems(v, length=None):
    """{field: what to do about it}. Empty when the game can be saved.
    `length`: the film's length in seconds, when known."""
    out = {}
    if not v["file"]:
        out["file"] = "Pick the film first."
    if not v["team"]:
        out["team"] = "Type the team's name."
    if not v["other"]:
        out["other"] = "Type the other team's name."
    elif v["other"].lower() == v["team"].lower():
        out["other"] = "Both teams have the same name."
    if v["team_shirt"] not in COLORS:
        out["team_shirt"] = "Pick the shirt color they wear in this film."
    if v["other_shirt"] not in COLORS:
        out["other_shirt"] = "Pick the shirt color they wear in this film."
    elif v["other_shirt"] == v["team_shirt"]:
        out["other_shirt"] = ("Both teams can't wear the same color. Pick the closest "
                              "different one.")
    if v["direction"] not in ("left", "right"):
        out["direction"] = "Pick the side they attack in the first half."
    last = -1.0
    for key, name in (("kickoff_time", "Kickoff"), ("first_half_end", "The end of the first half"),
                      ("second_half_start", "The second-half kickoff"), ("game_end", "The final whistle")):
        if not v[key]:
            continue
        t = seconds(v[key])
        if t is None:
            out[key] = "Use minutes:seconds, like 47:30."
        elif length and t >= length:
            out[key] = f"The film is only {config.format_time(length)} long."
        elif t <= last:
            out[key] = f"{name} has to come after the time before it."
        else:
            last = t
    start = seconds(v["kickoff_time"]) or 0
    if length and length - start > LONG_FILM and not v["second_half_start"]:
        out["second_half_start"] = ("Teams switch sides at halftime, so this is needed to get "
                                    "the second half the right way round.")
    for g in v["goals"]:
        if seconds(g["time"]) is None:
            out["goals"] = f"\"{g['time']}\" isn't a time. Use minutes:seconds, like 23:10."
    return out


def to_fields(v, old=None):
    """Form values -> the fields saved in games.yaml."""
    def kit(color, before):
        return before if before and shirt(before) == color else f"{color} shirts"
    kits = (old or {}).get("kit_colors") or {}
    goals = []
    for g in v["goals"]:
        goal = {"time": g["time"], "team": "other_team" if g["team"] == "other_team"
                else "analyzed_team"}
        if g["position"] in POSITIONS:
            goal["position"] = g["position"]
        if g["how"] in dict(HOW):
            goal["how"] = g["how"]
        goals.append(goal)
    return {"file": v["file"], "team_analyzed": "us" if v["mine"] == "yes" else "opponent",
            "analyzed_team_name": v["team"], "other_team_name": v["other"],
            "kit_colors": {"analyzed_team": kit(v["team_shirt"], kits.get("analyzed_team")),
                           "other_team": kit(v["other_shirt"], kits.get("other_team"))},
            "attacking_direction": v["direction"], "kickoff_time": v["kickoff_time"] or "00:00",
            "first_half_end": v["first_half_end"], "second_half_start": v["second_half_start"],
            "game_end": v["game_end"],
            "final_score": v["final_score"], "goal_times": goals, "playoff": v["playoff"],
            "opponent_strength": v["opponent_strength"] if v["opponent_strength"] in
            ("weaker", "similar", "stronger") else "similar", "notes": v["notes"]}


def new_entry(v, taken):
    fields = to_fields(v)
    return dict({"id": games_store.make_game_id(v["team"], v["other"], taken)}, **fields)
