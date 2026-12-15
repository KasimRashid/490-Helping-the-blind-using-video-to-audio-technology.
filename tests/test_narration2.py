import importlib
import os
import sys
import threading
import types
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class FakeEngine:
    def __init__(self, voices_error=False):
        self.voices_error, self.said, self.props, self.threads = voices_error, [], {}, set()

    def setProperty(self, name, value):
        self.threads.add(threading.get_ident())
        self.props[name] = value

    def getProperty(self, name):
        self.threads.add(threading.get_ident())
        if self.voices_error:
            raise OSError("GetVoices failed")
        return [types.SimpleNamespace(id="male"), types.SimpleNamespace(id="female")]

    def say(self, text):
        self.threads.add(threading.get_ident())
        self.said.append(text)

    def runAndWait(self):
        self.threads.add(threading.get_ident())


def load_narration(init):
    """Imports a fresh narration2 with a fake pyttsx3 whose init() is the given function.
    Forces the pyttsx3 path (used on Linux without espeak) so the fake is what speaks on
    every OS; on Windows/macOS the app itself uses the system speech command instead."""
    fake = types.ModuleType("pyttsx3")
    fake.init = init
    sys.modules["pyttsx3"] = fake
    sys.modules.pop("narration2", None)
    n = importlib.import_module("narration2")
    n._OS, n._linux_espeak = "Linux", lambda: None
    return n


class Narration2Tests(unittest.TestCase):
    def tearDown(self):
        sys.modules.pop("pyttsx3", None)
        sys.modules.pop("narration2", None)

    # A single long-lived pyttsx3 engine on its own thread is no longer used (it goes silent
    # after the first sentence on Windows), so this checks the current contract instead.
    def test_import_does_not_start_tts_and_voice_is_used(self):
        engine, calls = FakeEngine(), []
        n = load_narration(lambda: calls.append(threading.get_ident()) or engine)
        self.assertEqual(calls, [])
        self.assertTrue(n.speak("hello", voice_index=1))
        self.assertEqual(engine.said, ["hello"])
        self.assertEqual(engine.props["voice"], "female")

    def test_new_message_waits_for_gap(self):
        engine = FakeEngine()
        n = load_narration(lambda: engine)
        n.speak("hello")
        self.assertFalse(n.speak("again"))        # routine narration keeps MIN_GAP between sentences
        n._last_speak_time -= n.MIN_GAP
        self.assertTrue(n.speak("again"))
        self.assertEqual(engine.said, ["hello", "again"])

    def test_unavailable_tts_does_not_raise(self):
        def broken():
            raise OSError("SAPI unavailable")
        n = load_narration(broken)
        n.speak("hello")          # returns quietly
        n.speak("hello again")

    def test_voice_list_error_still_speaks(self):
        engine = FakeEngine(voices_error=True)
        n = load_narration(lambda: engine)
        n.speak("menu loaded")
        self.assertEqual(engine.said, ["menu loaded"])
        self.assertNotIn("voice", engine.props)

    def test_force_bypasses_repeat_cooldown(self):
        engine = FakeEngine()
        n = load_narration(lambda: engine)
        n.speak("Pizza costs $14.00.")
        n.speak("Pizza costs $14.00.")
        self.assertEqual(len(engine.said), 1)
        n.speak("Pizza costs $14.00.", force=True)
        self.assertEqual(len(engine.said), 2)


class WindowsWorkerTests(unittest.TestCase):
    def setUp(self):
        sys.modules.pop("narration2", None)
        self.n = importlib.import_module("narration2")
        self.once = []
        self.n._say_windows_once = lambda text, rate, gender: self.once.append(text)

    def tearDown(self):
        if self.n._worker is not None:
            self.n._worker.close()
        sys.modules.pop("narration2", None)

    def test_import_does_not_start_the_worker(self):
        self.assertIsNone(self.n._worker)

    def test_falls_back_to_one_process_per_sentence(self):
        def broken(silent=False):
            raise RuntimeError("no PowerShell")
        self.n._SpeechWorker = broken
        self.n._say_windows("hello", 160, 1)
        self.n._say_windows("again", 160, 1)
        self.assertEqual(self.once, ["hello", "again"])
        self.assertTrue(self.n._worker_failed)

    def test_dead_worker_is_replaced(self):
        made = []

        class Fake:
            def __init__(self, silent=False):
                made.append(self)
                self.proc = types.SimpleNamespace(poll=lambda: None)
                self.said = []

            def say(self, text, rate, gender):
                if len(made) == 1:
                    raise RuntimeError("speech worker ended")
                self.said.append(text)

            def close(self):
                pass

        self.n._SpeechWorker = Fake
        self.n._say_windows("hello", 160, 1)     # worker dies: this sentence uses the fallback
        self.n._say_windows("again", 160, 1)     # a new worker takes over
        self.assertEqual(self.once, ["hello"])
        self.assertEqual(len(made), 2)
        self.assertEqual(made[1].said, ["again"])

    @unittest.skipUnless(sys.platform == "win32", "Windows speech worker")
    def test_real_worker_speaks_repeatedly_and_stops(self):
        worker = self.n._SpeechWorker(silent=True)   # speaks to nowhere: no sound in tests
        self.n._worker = worker
        for text in ("person ahead", "chair on your left, nearby", "Crème brûlée costs $9.00."):
            worker.say(text, 0, "Female")
        self.n._SpeechWorker = None                 # must not need a new process
        self.n._say_windows("one more", 160, 1)
        self.assertEqual(self.once, [])
        self.assertIs(self.n._worker, worker)

        long = "this sentence keeps going for quite a while " * 20
        t = threading.Thread(target=worker.say, args=(long, -5, "Female"))
        t.start()
        threading.Event().wait(0.3)
        self.n.stop_speaking()
        t.join(3)
        self.assertFalse(t.is_alive(), "stop_speaking() did not cut the sentence off")


if __name__ == "__main__":
    unittest.main()
