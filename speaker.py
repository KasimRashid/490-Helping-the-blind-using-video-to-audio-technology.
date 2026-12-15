# One background thread does all speaking through narration2.speak.
#
# - routine(): background narration. Dropped if anything is speaking or waiting.
# - urgent():  a safety warning. Replaces waiting narration and cuts off background narration
#              that is playing, but never cuts off or jumps ahead of an answer.
# - reply():   an answer the user asked for. Drops waiting narration, warnings and reading,
#              cuts off background narration or reading that is playing, and goes next.
#              Callers pass force=True through kwargs so narration2 skips its repeat cooldown.
# - read():    a page of text, in pieces (document reader). Like reply(), but a new or
#              approaching danger (urgent) may break in; reading then picks up again from
#              the piece that was cut off. stop_reading() drops the rest.
#
# stop_fn (narration2.stop_speaking) cuts off the sentence that is playing. Without it, or
# when the speech engine can't be interrupted, a reply waits for the sentence to finish.

import threading


class Speaker:
    def __init__(self, speak_fn, stop_fn=None):
        self._speak = speak_fn
        self._stop = stop_fn
        self._cv = threading.Condition()
        self._queue = []          # (kind, text, kwargs); kind: "routine", "urgent", "reply", "reading"
        self._playing = None      # kind of the item being spoken, None when idle
        self._current = None      # the item being spoken
        self._running = True
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def routine(self, text, **kwargs):
        with self._cv:
            if self._playing or self._queue:
                return False
            self._queue.append(("routine", text, kwargs))
            self._cv.notify()
            return True

    def urgent(self, text, **kwargs):
        with self._cv:
            if self._playing == "reply" or self._playing == "urgent" or self.reply_waiting():
                return False      # the caller repeats the warning on the next frame
            reading = [item for item in self._queue if item[0] == "reading"]
            if self._playing == "reading" and self._stop is not None:
                reading.insert(0, self._current)     # read the cut-off piece again afterwards
            self._queue = [("urgent", text, kwargs)] + reading
            self._cut_off("routine")
            self._cut_off("reading")
            self._cv.notify()
            return True

    def reply(self, text, **kwargs):
        with self._cv:
            self._queue = [item for item in self._queue if item[0] == "reply"]
            self._queue.append(("reply", text, kwargs))
            self._cut_off("routine")
            self._cut_off("reading")
            self._cv.notify()

    def read(self, pieces, **kwargs):
        with self._cv:
            self._queue = [item for item in self._queue if item[0] == "reply"]
            self._queue += [("reading", text, kwargs) for text in pieces]
            self._cut_off("routine")
            self._cut_off("reading")
            self._cv.notify()

    def stop_reading(self):
        with self._cv:
            self._queue = [item for item in self._queue if item[0] != "reading"]
            self._cut_off("reading")
            self._cv.notify_all()

    def reading(self):
        """True while a page is being read (playing or waiting)."""
        with self._cv:
            return self._playing == "reading" or any(item[0] == "reading" for item in self._queue)

    def clear(self):
        """Drops everything still waiting (used when narration is muted)."""
        with self._cv:
            self._queue = []
            self._cv.notify_all()

    def reply_waiting(self):
        with self._cv:
            return any(item[0] == "reply" for item in self._queue)

    def wait_idle(self, timeout=5.0):
        """For tests: waits until nothing is queued or speaking."""
        with self._cv:
            return self._cv.wait_for(lambda: not self._queue and not self._playing, timeout)

    def stop(self):
        with self._cv:
            self._running = False
            self._cv.notify_all()

    def _cut_off(self, kind):
        # Called with the lock held
        if self._playing == kind and self._stop is not None:
            try:
                self._stop()
            except Exception as e:
                print(f"[AUDIO ERROR]: {e}")

    def _loop(self):
        while True:
            with self._cv:
                self._cv.wait_for(lambda: self._queue or not self._running)
                if not self._running:
                    return
                self._current = self._queue.pop(0)
                kind, text, kwargs = self._current
                self._playing = kind
            try:
                self._speak(text, **kwargs)
            except Exception as e:
                print(f"[AUDIO ERROR]: {e}")
            with self._cv:
                self._playing, self._current = None, None
                self._cv.notify_all()
