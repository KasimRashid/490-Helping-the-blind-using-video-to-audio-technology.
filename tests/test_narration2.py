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
    """Imports a fresh narration2 with a fake pyttsx3 whose init() is the given function."""
    fake = types.ModuleType("pyttsx3")
    fake.init = init
    sys.modules["pyttsx3"] = fake
    sys.modules.pop("narration2", None)
    return importlib.import_module("narration2")


class Narration2Tests(unittest.TestCase):
    def tearDown(self):
        sys.modules.pop("pyttsx3", None)
        sys.modules.pop("narration2", None)

    def test_import_does_not_start_tts_and_engine_lives_on_speech_thread(self):
        engine, calls = FakeEngine(), []
        n = load_narration(lambda: calls.append(threading.get_ident()) or engine)
        self.assertEqual(calls, [])
        n.speak("hello", voice_index=0)
        n.speak("again")
        self.assertEqual(engine.said, ["hello", "again"])
        self.assertEqual(len(calls), 1)
        self.assertNotIn(threading.get_ident(), calls + list(engine.threads))
        self.assertEqual(engine.threads, set(calls))
        self.assertEqual(engine.props["voice"], "female")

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


if __name__ == "__main__":
    unittest.main()
