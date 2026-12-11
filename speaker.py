# One background thread does all speaking through narration2.speak.
#
# - routine(): background narration. Dropped if anything is speaking or waiting.
# - reply():   an answer the user asked for. Drops waiting routine messages and goes next.
#              Callers pass force=True through kwargs so narration2 skips its repeat cooldown.
#
# pyttsx3 cannot be interrupted mid-sentence safely, so a reply waits at most for the
# sentence that is already playing, then plays before any new narration.

import threading


class Speaker:
    def __init__(self, speak_fn):
        self._speak = speak_fn
        self._cv = threading.Condition()
        self._queue = []          # (is_reply, text, kwargs)
        self._busy = False
        self._running = True
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def routine(self, text, **kwargs):
        with self._cv:
            if self._busy or self._queue:
                return False
            self._queue.append((False, text, kwargs))
            self._cv.notify()
            return True

    def reply(self, text, **kwargs):
        with self._cv:
            self._queue = [item for item in self._queue if item[0]]
            self._queue.append((True, text, kwargs))
            self._cv.notify()

    def clear(self):
        """Drops everything still waiting (used when narration is muted)."""
        with self._cv:
            self._queue = []
            self._cv.notify_all()

    def reply_waiting(self):
        with self._cv:
            return any(item[0] for item in self._queue)

    def wait_idle(self, timeout=5.0):
        """For tests: waits until nothing is queued or speaking."""
        with self._cv:
            return self._cv.wait_for(lambda: not self._queue and not self._busy, timeout)

    def stop(self):
        with self._cv:
            self._running = False
            self._cv.notify_all()

    def _loop(self):
        while True:
            with self._cv:
                self._cv.wait_for(lambda: self._queue or not self._running)
                if not self._running:
                    return
                _, text, kwargs = self._queue.pop(0)
                self._busy = True
            try:
                self._speak(text, **kwargs)
            except Exception as e:
                print(f"[AUDIO ERROR]: {e}")
            with self._cv:
                self._busy = False
                self._cv.notify_all()
