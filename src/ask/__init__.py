"""The coach's chat: questions in plain words, answered from the coach's own games.

    facts.py      what the film shows, as plain data, and every moment that may be quoted
    builtin.py    free answers written by rules, on this computer
    agent.py      optional: Claude looks things up in those facts and answers anything
    chat.py       one conversation per matchup, saved on this computer

Both kinds of answer look the same: {"text": ..., "drills": [...], "by": "app" | "claude"}.
A moment is written [1@46:55] (film 1 at 46:55) and becomes a button that plays it. Only
moments that are in the facts become buttons, so an answer can't point at made-up film.
"""
