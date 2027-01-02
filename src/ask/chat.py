"""One conversation per matchup, saved as a small file on this computer.

    chats.ask("lions_vs_tigers", question, facts, key=None)
    chats.read(name)     -> [{"question", "text", "drills", "by", "refs", ...}, ...]
    chats.waiting(name)  -> {"question", "text"} while Claude is working, else None

Free answers are there at once. Claude's take a little while, so they run in the
background and the page asks how it's going.
"""
import json
import threading
import traceback

from src.ask import agent, builtin
from src.ask.facts import REF
from src.claude_api import ApiKeyProblem

LONGEST = 600                # characters in one question
KEEP = 40                    # answers kept per matchup


class Chats:
    def __init__(self, folder, think=None):
        """`folder`: a function giving where chats are saved. `think`: what asks Claude."""
        self._folder, self._think = folder, think or agent.reply
        self._waiting, self._lock = {}, threading.Lock()

    def _file(self, name):
        return self._folder() / f"{name}.json"

    def read(self, name):
        try:
            found = json.loads(self._file(name).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        return found if isinstance(found, list) else []

    def waiting(self, name):
        with self._lock:
            return dict(self._waiting[name]) if name in self._waiting else None

    def clear(self, name):
        if not self.waiting(name):
            self._file(name).unlink(missing_ok=True)

    def ask(self, name, question, facts, key=None):
        """Answer now (free) or start Claude. False when there's nothing to ask or one
        question is still being worked on."""
        question = " ".join(question.split())[:LONGEST]
        with self._lock:
            if not question or name in self._waiting:
                return False
            if key:
                self._waiting[name] = {"question": question, "text": "Thinking about it"}
        if key:
            threading.Thread(target=self._ask_claude, args=(name, question, facts, key),
                             daemon=True, name="ask").start()
        else:
            self._save(name, question, builtin.answer(question, facts), facts)
        return True

    def _ask_claude(self, name, question, facts, key):
        def say(text):
            with self._lock:
                self._waiting[name]["text"] = text
        problem = None
        try:
            history = [(a["question"], _marks_now(a, facts)) for a in self.read(name)]
            answer = self._think(question, history, facts, key, say)
        except ApiKeyProblem as err:
            problem = str(err)
        except Exception as err:
            traceback.print_exc()                     # details for the black window
            problem = f"Something went wrong while asking Claude: {err}."
        try:
            if problem:                               # the free answer is better than none
                answer = dict(builtin.answer(question, facts), problem=problem)
            self._save(name, question, answer, facts)
        finally:
            with self._lock:
                self._waiting.pop(name, None)

    def _save(self, name, question, answer, facts):
        saved = dict(answer, question=question, refs=facts.known(answer["text"]))
        file = self._file(name)
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(json.dumps((self.read(name) + [saved])[-KEEP:], ensure_ascii=False, indent=1),
                        encoding="utf-8")


def _marks_now(saved, facts):
    """An earlier answer with its film marks as they are today: film 2 may have become film 1."""
    def mark(found):
        moment = saved.get("refs", {}).get(found.group(1))
        ref = facts.ref(moment["game"], moment["time"]) if moment else None
        return f"[{ref}]" if ref in facts.refs else ""
    return REF.sub(mark, saved["text"]) or "(no answer)"
