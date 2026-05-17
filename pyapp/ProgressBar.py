# -*- coding: utf-8 -*-

import sys
import time
from subprocess import Popen, PIPE

from multiprocess import Process, Queue

import alfred

WORKFLOW_DIR = alfred.get_workflow_dir()
CD_PATH = f"{WORKFLOW_DIR}/cocoaDialog.app/Contents/MacOS/cocoaDialog"


def _spawn_cocoa_dialog(cmd):
    """Spawn cocoaDialog. Return the Popen on success, or None if it can't
    run (e.g. on Apple Silicon without Rosetta the bundled x86_64-only
    cocoaDialog fails with `OSError: [Errno 86] Bad CPU type in executable`).
    Failing soft here keeps the import flow alive — without this guard, the
    worker process that owns the progress bar dies and the parent waits
    forever on its result queue.
    """
    try:
        return Popen(cmd, stdin=PIPE, encoding="utf-8")
    except OSError as e:
        print(
            f"[ProgressBar] cocoaDialog unavailable ({e}); "
            "falling back to stderr progress.",
            file=sys.stderr,
        )
        return None


class _StderrBar:
    """Drop-in stand-in for cocoaDialog.proc when the real binary is
    unusable. Accepts writes/flushes/kill silently and just echoes to
    stderr so the user still sees progress in Alfred's debugger."""

    def __init__(self):
        class _Stdin:
            def write(self_inner, s):
                # cocoaDialog protocol is "<percent> <message>\n"; pass
                # the line through verbatim so the user can read it.
                sys.stderr.write(s)

            def flush(self_inner):
                sys.stderr.flush()

        self.stdin = _Stdin()

    def kill(self):
        pass


class ProgressBar:

    def __init__(self, title="Progress", message="", percent=0.01):
        cmd = [
            CD_PATH,
            "progressbar",
            "--title",
            title,
            "--text",
            message,
            "--percent",
            str(percent),
        ]
        self.proc = _spawn_cocoa_dialog(cmd) or _StderrBar()
        self.message = message
        self.start_time = time.time()

    def update(self, percent, message):
        elapsed_seconds = time.time() - self.start_time
        estimated_total_seconds = elapsed_seconds * 100 / max(percent, 1e-6)
        estimated_remaining_seconds = estimated_total_seconds - elapsed_seconds
        rs = int(estimated_remaining_seconds) % 60
        rm = int(estimated_remaining_seconds) // 60
        eta_n_message = f"[ETA {rm:02d}:{rs:02d}] {message}"
        try:
            self.proc.stdin.write(f"{int(percent)} {eta_n_message}\n")
            self.proc.stdin.flush()
        except (OSError, ValueError, BrokenPipeError):
            # cocoaDialog died mid-run; degrade to stderr for the rest.
            self.proc = _StderrBar()

    def finish(self):
        try:
            self.proc.kill()
        except Exception:
            pass


class IndefiniteProgressBar:

    def __init__(self, title="Progress", message=""):
        cmd = [
            CD_PATH,
            "progressbar",
            "--title",
            title,
            "--text",
            message,
            "--indeterminate",
        ]
        self.proc = _spawn_cocoa_dialog(cmd) or _StderrBar()
        self.message = message
        self.start_time = time.time()

    def update(self, message):
        elapsed_seconds = time.time() - self.start_time
        es = int(elapsed_seconds) % 60
        em = int(elapsed_seconds) // 60
        time_n_message = f"[Elapsed {em:02d}:{es:02d}] {message}"
        try:
            self.proc.stdin.write(f"0 {time_n_message}\n")
            self.proc.stdin.flush()
        except (OSError, ValueError, BrokenPipeError):
            self.proc = _StderrBar()

    def finish(self):
        try:
            self.proc.kill()
        except Exception:
            pass


class NoOpAcc:
    def add(self, items):
        pass

    def finish(self):
        pass


def run_parallely_with_progress_bar(
    items, func, msgfunc, accumulator=NoOpAcc(), title=""
):
    PROC_COUNT = 5

    total = len(items)

    task_queue = Queue()
    done_queue = Queue()

    def pb_updater(inq, results_q):
        pb = ProgressBar(title)
        for i in range(total):
            msg, result = results_q.get()
            accumulator.add(result)
            pb.update(percent=((i + 1) * 100) / total, message=msg)
        pb.finish()
        accumulator.finish()

        # tell the workers to stop
        for i in range(PROC_COUNT):
            inq.put("STOP")

    def worker(inq, outq):
        for item in iter(inq.get, "STOP"):
            result = func(item)
            outq.put((msgfunc(item), result))

    for i in range(PROC_COUNT):
        Process(target=worker, args=(task_queue, done_queue)).start()

    updater = Process(target=pb_updater, args=(task_queue, done_queue))
    updater.start()
    for item in items:
        task_queue.put(item)


def _run_parallely_with_progress_bar(items, func, msgfunc, title):
    pb = ProgressBar(title)
    total = len(items)

    for i, item in enumerate(items):
        pb.update(percent=((i + 1) * 100) / total, message=msgfunc(item))
        func(item)

    pb.finish()
