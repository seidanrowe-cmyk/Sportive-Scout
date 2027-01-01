"""Analyses that run in the background, one film at a time.

Watching a film takes many minutes. It runs in its own thread, so the coach can
read another report, close the page or come back later. A second film waits its
turn (two at once would only make both slower). Stopping keeps every moment
already watched; starting again picks up from there.

    jobs.start(game_id, mode="fast", minutes=None, claude_key=None)
    jobs.state(game_id) -> {"status": "running", "share": 0.4, "text": "..."} or None
    jobs.stop(game_id)
"""
import queue
import threading
import traceback

from src import auto_analysis, claude_api, config
from src.detector import DetectorUnavailable

ACTIVE = ("waiting", "running", "stopping")


class Jobs:
    def __init__(self, work=None):
        self._work = work or analyze
        self._jobs = {}                      # game id -> state
        self._queue = queue.Queue()
        self._lock = threading.Lock()
        self._worker = None

    def start(self, game_id, **options):
        """Queue a film. Asking again while it's running changes nothing."""
        with self._lock:
            if self._jobs.get(game_id, {}).get("status") in ACTIVE:
                return False
            self._jobs[game_id] = {"status": "waiting", "share": 0.0,
                                   "text": "Waiting for the other film to finish"
                                   if self._busy() else "Starting"}
            self._queue.put((game_id, options))
            if self._worker is None or not self._worker.is_alive():
                self._worker = threading.Thread(target=self._run, daemon=True, name="film")
                self._worker.start()
            return True

    def _busy(self):
        return any(j["status"] in ("running", "stopping") for j in self._jobs.values())

    def state(self, game_id):
        with self._lock:
            job = self._jobs.get(game_id)
            return dict(job) if job else None

    def active(self, game_id):
        return (self.state(game_id) or {}).get("status") in ACTIVE

    def stop(self, game_id):
        with self._lock:
            job = self._jobs.get(game_id)
            if not job or job["status"] not in ACTIVE:
                return False
            if job["status"] == "waiting":
                job.update(status="stopped", text="Stopped before it started.")
            else:
                job.update(status="stopping", text="Stopping after this moment")
            return True

    def forget(self, game_id):
        """Clear a finished job's message (its game was edited or deleted)."""
        with self._lock:
            if self._jobs.get(game_id, {}).get("status") not in ACTIVE:
                self._jobs.pop(game_id, None)

    def _run(self):
        while True:
            game_id, options = self._queue.get()
            with self._lock:
                job = self._jobs.get(game_id)
                if not job or job["status"] != "waiting":
                    continue                          # stopped while it waited
                job.update(status="running", text="Starting")

            def progress(share, text):
                with self._lock:
                    if job["status"] == "stopping":
                        raise auto_analysis.Stopped()
                    job.update(share=round(min(max(share, 0.0), 1.0), 4), text=text)
            try:
                note = self._work(game_id, progress, **options)
                done = {"status": "done", "share": 1.0, "text": "The report is ready.",
                        "note": note}
            except auto_analysis.Stopped:
                done = {"status": "stopped",
                        "text": "Stopped. Everything watched so far is kept."}
            except (auto_analysis.AnalysisError, DetectorUnavailable) as err:
                done = {"status": "failed", "text": str(err)}
            except Exception as err:
                traceback.print_exc()                 # details for the black window
                done = {"status": "failed", "text": f"Something went wrong while watching the "
                        f"film: {err}. Start again to carry on from the same place."}
            with self._lock:
                job.update(done)


def analyze(game_id, progress, mode="fast", minutes=None, claude_key=None, watch="key"):
    """The whole analysis of one game: free tracking, then (with a key) Claude's look
    at the key moments. Returns a note for the coach, or None."""
    game = config.get_game(config.load_config(config.GAMES_FILE), game_id)
    share_for_tracking = 0.8 if claude_key else 1.0
    auto_analysis.run(game, mode, minutes,
                      lambda share, text: progress(share * share_for_tracking, text))
    if not claude_key:
        return None
    return claude_step(game, claude_key,
                       lambda share, text: progress(0.8 + 0.2 * share, text), watch)


def claude_step(game, key, progress, watch="key"):
    """Claude's look at the key moments. A problem here never loses the free
    analysis: it comes back as a sentence to show next to the report."""
    progress(0.0, "Finding the key moments")
    try:
        found = auto_analysis.prepare_close_looks(game, watch)
        if not found["moments"]:
            return ("Claude had no key moments to look at. Add the goal times to this game to "
                    "give it some.")
        result = auto_analysis.send_close_looks(game, key, progress, watch)
    except auto_analysis.Stopped:
        raise
    except claude_api.ApiKeyProblem as err:
        return f"The free analysis is done, but Claude's part didn't run: {err}"
    except Exception as err:
        return (f"The free analysis is done, but Claude's part stopped: {err}. Analyze again to "
                "retry; finished moments are kept and not paid for twice.")
    left = ""
    if result["reached"] < result["moments"]:
        left = (f" It stopped at the price limit, with {result['moments'] - result['reached']} "
                "moments not looked at.")
    return f"Claude looked at {result['sent']} moments (about ${result['spent']:.2f}).{left}"
