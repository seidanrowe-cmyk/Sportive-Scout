"""Turns a saved answer into safe HTML: text with film buttons, and drills with a drawing."""
import re

from markupsafe import Markup, escape

from src.ask.facts import REF
from src.config import parse_time
from src.web import pitch_svg


def ideas(opponent):
    """Questions to start from."""
    return [f"What drills get us ready for {opponent}'s press?",
            "Which of their players should we mark or double-team?",
            "What is our team's biggest weakness?",
            f"How do we beat {opponent}?"]


def answer(saved, source, films):
    """`films`: ids of the films in this report. A mark in a film that's gone is dropped."""
    refs = {r: m for r, m in (saved.get("refs") or {}).items() if m["game"] in films}
    return {"question": saved["question"], "html": text(saved["text"], refs, source),
            "drills": [dict(d, picture=pitch_svg.drill(d["players"], d.get("moves") or [])
                            if d.get("players") else None) for d in saved.get("drills") or []],
            "by": saved.get("by"), "problem": saved.get("problem"), "spent": saved.get("spent")}


def text(raw, refs, source):
    """Paragraphs, "- " lists, **bold** and film marks. Everything else is shown as typed."""
    out, bullets = [], []

    def close():
        if bullets:
            out.append("<ul>" + "".join(f"<li>{b}</li>" for b in bullets) + "</ul>")
            bullets.clear()
    for line in raw.splitlines():
        line = line.strip()
        item = re.match(r"(?:[-*\u2022]|\d+\.)\s+(.*)", line)
        if item:
            bullets.append(_inline(item.group(1), refs, source))
        elif line:
            close()
            out.append(f"<p>{_inline(line.lstrip('# '), refs, source)}</p>")
    close()
    return Markup("".join(out))


def _inline(line, refs, source):
    html = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", str(escape(line)))
    return REF.sub(lambda m: _button(refs.get(m.group(1)), source), html).strip()


def _button(moment, source):
    """A mark that isn't a real moment disappears: no answer can point at made-up film."""
    if not moment:
        return ""
    time = escape(moment["time"])
    if source == "sample":
        return f'<b class="ref">{time}</b>'
    return (f'<button type="button" class="ref" data-play="{escape(moment["game"])}" '
            f'data-t="{parse_time(moment["time"]):.0f}" aria-label="Play the film at {time}">{time}</button>')
