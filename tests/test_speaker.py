import os
import sys
import threading
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from speaker import Speaker


class FakeSpeech:
    """Records what was spoken. The first call blocks until released, like a long sentence."""

    def __init__(self):
        self.spoken, self.started, self.release = [], threading.Event(), threading.Event()

    def __call__(self, text, **kwargs):
        self.spoken.append(text)
        self.started.set()
        self.release.wait(2)


class SpeakerTests(unittest.TestCase):
    def test_reply_goes_before_waiting_narration(self):
        fake = FakeSpeech()
        s = Speaker(fake)
        self.assertTrue(s.routine("person ahead"))
        fake.started.wait(1)
        # While narration is playing, new narration is dropped and the reply waits its turn
        self.assertFalse(s.routine("chair on the left"))
        s.reply("Steak Frites costs $24.00.")
        self.assertFalse(s.routine("cup ahead"))
        fake.release.set()
        self.assertTrue(s.wait_idle(2))
        self.assertEqual(fake.spoken, ["person ahead", "Steak Frites costs $24.00."])
        s.stop()

    def test_two_replies_both_play(self):
        fake = FakeSpeech()
        fake.release.set()
        s = Speaker(fake)
        s.reply("one")
        s.reply("two")
        self.assertTrue(s.wait_idle(2))
        self.assertEqual(fake.spoken, ["one", "two"])
        s.stop()


    def test_clear_drops_waiting_speech(self):
        fake = FakeSpeech()
        s = Speaker(fake)
        s.routine("person ahead")
        fake.started.wait(1)
        s.reply("Pizza costs $14.00.", force=True)
        s.clear()
        fake.release.set()
        self.assertTrue(s.wait_idle(2))
        self.assertEqual(fake.spoken, ["person ahead"])
        s.stop()


if __name__ == "__main__":
    unittest.main()
