"""The one-screen summary a coach reads first: 3 takeaways and 1 drill.

It picks from the same findings as the full report (insights.py), so every line
has the count and film times behind it. Order of the takeaways:
  1. their weakness we can use (preferring one that fits a strength of ours),
  2. their strength to watch out for (preferring one that hits a weakness of ours),
  3. our weakness to fix this week.
Empty slots are filled from the next-best findings, so there are 3 when the film
shows at least 3 things. The drill fixes our main weakness; with none, it
practices using their main weakness.
"""
from src.insights import game_plan, strengths, weaknesses

KIND_LABEL = {"use": "Use this", "watch": "Watch out", "fix": "Fix this week"}
RANK = {"strong pattern": 0, "possible pattern": 1, "seen once": 2}

# Drills to fix one of OUR weaknesses, keyed by the finding's first tag.
FIX_DRILLS = {
    "fouls": {
        "name": "Defend without fouling",
        "setup": "30 x 20 m in front of the box, attackers 1-against-1 with a second defender behind.",
        "how": "Attackers dribble at the box. A foul counts as a goal. Defenders score by "
               "steering them wide or winning it on their feet.",
        "point": "Slow them down, stay on your feet and wait for the cover.",
        "minutes": 12},
    "press": {
        "name": "Play out under pressure",
        "setup": "Half field. Keeper + 4 defenders + 2 midfielders against 4 pressers.",
        "how": "Build from the keeper to a target zone past halfway. Pressers who win "
               "the ball try to score straight away.",
        "point": "Show for the ball early, and play the safe pass when the press is on.",
        "minutes": 15},
    "attack": {
        "name": "Defend the flank",
        "setup": "Wide channel 30 x 20 m, 2 attackers against a fullback and a winger.",
        "how": "Attackers try to cross from the end zone. Defenders win it and dribble out.",
        "point": "Force the attacker outside, and the second defender covers, never both diving in.",
        "minutes": 15},
    "shooting": {
        "name": "Protect the box",
        "setup": "Edge of the box, 5 attackers against 4 defenders and a keeper.",
        "how": "Attackers have 8 seconds to get a shot off. Defenders score a point for "
               "every blocked shot or clearance.",
        "point": "Close the shooter down fast and stay on your feet.",
        "minutes": 15},
    "set_piece": {
        "name": "Defend corners",
        "setup": "Full team, 10 corners from each side against our first-choice defenders.",
        "how": "Coach calls the delivery (near post, far post, short). Reset after each one.",
        "point": "Everyone knows their job before the kick, and someone attacks the first ball.",
        "minutes": 15},
    "counter": {
        "name": "Rest defense",
        "setup": "Two thirds of the field, 6 attackers against 4 defenders, 3 counter-attackers waiting.",
        "how": "When the attack loses the ball, the 3 counter-attackers break and 3 of the "
               "attackers must stop them within 6 seconds.",
        "point": "Keep two or three players behind the ball when we attack.",
        "minutes": 15},
    "long_ball": {
        "name": "Drop and cover",
        "setup": "Half field, back line of 4 against 2 fast forwards; a server at halfway.",
        "how": "Server plays balls over or through the line. Defenders turn, recover and clear.",
        "point": "When the passer has time, the line drops together a few steps.",
        "minutes": 12},
    "possession": {
        "name": "Step up together",
        "setup": "Half field, back 4 and 2 midfielders against 6 attackers.",
        "how": "On a backward pass or a bad touch, the whole line steps up on a shout.",
        "point": "One voice calls it, and the whole line moves at once.",
        "minutes": 12},
    "few_chances": {
        "name": "Combination to finish",
        "setup": "Edge of the box with a keeper, attackers in waves of 3.",
        "how": "One-two at the top of the box, then shoot within two touches. Next wave goes.",
        "point": "Get the shot off early; a blocked shot is better than no shot.",
        "minutes": 15},
}

# Drills to USE one of THEIR weaknesses, keyed the same way.
USE_DRILLS = {
    "fouls": {
        "name": "Free kicks into the box",
        "setup": "Free kicks from 25 to 35 m, both sides and the middle, full box.",
        "how": "Run at defenders near the box, win the kick, then play it: 5 from each spot.",
        "point": "Run at them near the box, and have the kick ready.",
        "minutes": 15},
    "press": {
        "name": "Press triggers",
        "setup": "Half field, 6 pressers against a keeper + 4 defenders building out.",
        "how": "Pressers win the ball and score within 8 seconds for 2 points.",
        "point": "Press together on a cue (a back pass or a bad touch), not one at a time.",
        "minutes": 15},
    "attack": {
        "name": "Overload one flank",
        "setup": "Wide area + box, 3 attackers against 2 defenders on one side.",
        "how": "Get to the end line and cross for two runners. Switch sides every 5 minutes.",
        "point": "Make the 3-against-2 on the side where they are weak.",
        "minutes": 15},
    "shooting": {
        "name": "Shoot early",
        "setup": "Edge of the box with a keeper, attackers in pairs.",
        "how": "Lay-off and shoot first time; the second player follows in for rebounds.",
        "point": "Shoot when the window opens; always follow the shot in.",
        "minutes": 12},
    "set_piece": {
        "name": "Our set-piece routines",
        "setup": "Full team, attacking corners and free kicks near the box.",
        "how": "Run our two best routines 5 times each against live defenders.",
        "point": "Same signal, same runs, every time.",
        "minutes": 15},
    "counter": {
        "name": "Fast break",
        "setup": "Full field, 3 attackers against 2 recovering defenders.",
        "how": "Start from a won ball in our half; score within 10 seconds.",
        "point": "First pass forward, runners go wide.",
        "minutes": 12},
    "long_ball": {
        "name": "Runs in behind",
        "setup": "Half field, midfielder with the ball, 2 forwards against a high back line.",
        "how": "Forwards time diagonal runs; the passer plays the ball into space behind.",
        "point": "Stay onside, and run on the passer's head-up.",
        "minutes": 12},
    "possession": {
        "name": "Switch the play",
        "setup": "Wide area, 3 zones across, 8 attackers against 6 defenders.",
        "how": "Score by getting the ball from one wide zone to the other in 3 passes or fewer.",
        "point": "Move the ball fast; the space opens on the far side.",
        "minutes": 15},
}


def _drill_key(finding):
    tag = finding["tags"][0] if finding["tags"] else ""
    return "attack" if tag.startswith("attack_") else tag


def _best(items):
    """Strongest evidence first, then the most times seen."""
    return sorted(items, key=lambda f: (RANK.get(f["evidence"], 3), -f["count"]))


def _takeaway(kind, f, team):
    action = f["action"]
    if kind == "fix":
        # A weakness's own action says how an OPPONENT would use it; for our own
        # weakness the coach needs the fix instead.
        drill = FIX_DRILLS.get(_drill_key(f))
        action = drill["point"] if drill else "Work on this in training this week."
    return {"kind": kind, "label": KIND_LABEL[kind], "team": team,
            "title": f["title"], "action": action, "evidence": f["evidence"],
            "count": f["count"], "timestamps": f["timestamps"][:3],
            "moments": f.get("moments", [])[:3], "tags": f["tags"]}


def build(us, them):
    """{'takeaways': [...up to 3], 'drill': {...} or None}."""
    plan = game_plan(us, them)
    their_w = [m["item"] for m in plan["exploit"] if m["matches"]] + _best(weaknesses(them))
    their_s = [m["item"] for m in plan["counter"] if m["matches"]] + _best(strengths(them))
    our_w = plan["fix"] + _best(weaknesses(us))

    pools = [("use", them["team"], their_w), ("watch", them["team"], their_s),
             ("fix", us["team"], our_w)]
    picked, seen = [], set()

    def take(kind, team, pool):
        for f in pool:
            if f["title"] not in seen:
                seen.add(f["title"])
                picked.append(_takeaway(kind, f, team))
                return True
        return False

    for kind, team, pool in pools:          # one of each kind first
        take(kind, team, pool)
    for kind, team, pool in pools:          # then fill up to 3 from what's left
        while len(picked) < 3 and take(kind, team, pool):
            pass
    picked.sort(key=lambda t: list(KIND_LABEL).index(t["kind"]))
    return {"takeaways": picked[:3], "drill": _drill(our_w, their_w)}


def _drill(our_w, their_w):
    for f in our_w:
        drill = FIX_DRILLS.get(_drill_key(f))
        if drill:
            return dict(drill, why=f"Fixes: {f['title']}")
    for f in their_w:
        drill = USE_DRILLS.get(_drill_key(f))
        if drill:
            return dict(drill, why=f"Uses: {f['title']}")
    return None


def times_seen(t):
    """'Seen 6 times on film (strong pattern)' in coach words. Findings about a share
    of the game (like how deep they defend) count frames, not events, so those
    just say how strong the pattern is."""
    if not t["timestamps"]:
        return f"{t['evidence'].capitalize()} across the moments watched"
    n = t["count"]
    return f"Seen {n} time{'s' if n != 1 else ''} on film ({t['evidence']})"


def markdown(us, them, summary):
    """The same summary as text, to print or send."""
    lines = [f"# {us['team']} vs {them['team']}: coach summary", ""]
    for i, t in enumerate(summary["takeaways"], start=1):
        lines += [f"**{i}. {t['label']}: {t['title']}**", "", t["action"], "",
                  f"_{times_seen(t)}"
                  + (f". Check on film at {', '.join(t['timestamps'])}" if t["timestamps"] else "")
                  + "._", ""]
    d = summary["drill"]
    if d:
        lines += [f"## Drill this week: {d['name']} ({d['minutes']} min)", "",
                  f"_{d['why']}_", "", f"- **Set up:** {d['setup']}",
                  f"- **How it works:** {d['how']}", f"- **Coaching point:** {d['point']}", ""]
    lines.append("Made with Sportive Scout. Every point comes from the logged film; "
                 "'seen once' means check it before you act on it.")
    return "\n".join(lines)
