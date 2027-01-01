"""Background analysis: progress, waiting in line, stopping, plain-words failures."""
import threading
import time

from src.auto_analysis import AnalysisError
from src.jobs import Jobs


def wait(jobs, game_id, *statuses):
    for _ in range(200):
        state = jobs.state(game_id)
        if state["status"] in statuses:
            return state
        time.sleep(0.01)
    raise AssertionError(state)


def test_runs_reports_progress_and_finishes():
    jobs = Jobs(lambda game_id, progress, mode: progress(0.5, mode) or f"note for {game_id}")
    assert jobs.start("a", mode="fast")
    state = wait(jobs, "a", "done")
    assert state["share"] == 1.0 and state["note"] == "note for a"


def test_second_film_waits_and_stop_keeps_the_app_working():
    go = threading.Event()

    def work(game_id, progress):
        while not go.is_set():
            progress(0.1, "watching")
            time.sleep(0.005)
    jobs = Jobs(work)
    jobs.start("a")
    wait(jobs, "a", "running")
    jobs.start("b")
    assert not jobs.start("a")                   # already running
    assert jobs.state("b")["status"] == "waiting"
    assert jobs.stop("a")
    wait(jobs, "a", "stopped")
    wait(jobs, "b", "running")
    go.set()
    wait(jobs, "b", "done")


def test_a_failure_is_explained_and_can_be_retried():
    def work(game_id, progress):
        raise AnalysisError("No players found in this film.")
    jobs = Jobs(work)
    jobs.start("a")
    assert wait(jobs, "a", "failed")["text"] == "No players found in this film."
    assert jobs.start("a")


def test_stopped_while_waiting_never_runs():
    ran, go = [], threading.Event()
    jobs = Jobs(lambda game_id, progress: (ran.append(game_id), go.wait(2)))
    jobs.start("a")
    wait(jobs, "a", "running")
    jobs.start("b")
    jobs.stop("b")
    go.set()
    wait(jobs, "a", "done")
    time.sleep(0.05)
    assert ran == ["a"] and jobs.state("b")["status"] == "stopped"
