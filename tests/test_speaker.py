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

class InterruptTests(unittest.TestCase):
    """With a stop function (narration2.stop_speaking), playing narration can be cut off.
    Here stopping releases the fake's long first sentence."""

    def make(self):
        fake = FakeSpeech()
        return fake, Speaker(fake, stop_fn=fake.release.set)

    def test_reply_cuts_off_background_narration(self):
        fake, s = self.make()
        s.routine("person ahead")
        fake.started.wait(1)
        s.reply("Pizza costs $14.00.", force=True)
        self.assertTrue(fake.release.is_set())      # narration was cut off, the answer is next
        self.assertTrue(s.wait_idle(1))
        self.assertEqual(fake.spoken, ["person ahead", "Pizza costs $14.00."])
        s.stop()

    def test_warning_cuts_off_narration(self):
        fake, s = self.make()
        s.routine("person ahead")
        fake.started.wait(1)
        self.assertTrue(s.urgent("Warning, car ahead, close", urgent=True))
        self.assertTrue(fake.release.is_set())
        self.assertFalse(s.routine("chair on the left"))
        self.assertTrue(s.wait_idle(1))
        self.assertEqual(fake.spoken, ["person ahead", "Warning, car ahead, close"])
        s.stop()

    def test_warning_never_cuts_off_or_skips_an_answer(self):
        fake, s = self.make()
        s.reply("Pizza costs $14.00.", force=True)
        fake.started.wait(1)
        self.assertFalse(s.urgent("Warning, car ahead, close", urgent=True))
        self.assertFalse(fake.release.is_set())     # the answer keeps playing
        s.reply("Tiramisu costs $7.25.", force=True)
        self.assertFalse(s.urgent("Warning, car ahead, close", urgent=True))
        fake.release.set()
        self.assertTrue(s.wait_idle(2))
        self.assertEqual(fake.spoken, ["Pizza costs $14.00.", "Tiramisu costs $7.25."])
        s.stop()

    def test_narration_resumes_after_an_answer(self):
        fake, s = self.make()
        fake.release.set()
        s.reply("Pizza costs $14.00.", force=True)
        self.assertTrue(s.wait_idle(2))
        self.assertTrue(s.routine("person ahead"))
        self.assertTrue(s.wait_idle(2))
        self.assertEqual(fake.spoken, ["Pizza costs $14.00.", "person ahead"])
        s.stop()


class ReadingTests(unittest.TestCase):
    """Document reading: pieces in order, a danger may break in, a new request replaces it."""

    def make(self):
        fake = FakeSpeech()
        return fake, Speaker(fake, stop_fn=fake.release.set)

    def test_pieces_are_read_in_order_and_narration_waits(self):
        fake, s = self.make()
        fake.release.set()
        s.read(["First paragraph.", "Second paragraph."], force=True)
        self.assertTrue(s.reading())
        self.assertFalse(s.routine("person ahead"))
        self.assertTrue(s.wait_idle(2))
        self.assertFalse(s.reading())
        self.assertEqual(fake.spoken, ["First paragraph.", "Second paragraph."])
        s.stop()

    def test_reading_cuts_off_background_narration(self):
        fake, s = self.make()
        s.routine("person ahead")
        fake.started.wait(1)
        s.read(["Keep this door closed."])
        self.assertTrue(fake.release.is_set())
        self.assertTrue(s.wait_idle(2))
        self.assertEqual(fake.spoken, ["person ahead", "Keep this door closed."])
        s.stop()

    def test_danger_breaks_in_and_reading_resumes_from_the_cut_piece(self):
        fake, s = self.make()
        s.read(["First paragraph.", "Second paragraph."])
        fake.started.wait(1)
        self.assertTrue(s.urgent("Danger! Car ahead, close.", urgent=True))
        self.assertTrue(s.wait_idle(2))
        self.assertEqual(fake.spoken, ["First paragraph.", "Danger! Car ahead, close.",
                                       "First paragraph.", "Second paragraph."])
        s.stop()

    def test_stop_reading_drops_the_rest(self):
        fake, s = self.make()
        s.read(["First paragraph.", "Second paragraph.", "Third paragraph."])
        fake.started.wait(1)
        s.stop_reading()
        self.assertTrue(fake.release.is_set())
        self.assertTrue(s.wait_idle(2))
        self.assertFalse(s.reading())
        self.assertEqual(fake.spoken, ["First paragraph."])
        s.stop()

    def test_a_new_request_replaces_the_reading(self):
        fake, s = self.make()
        s.read(["First paragraph.", "Second paragraph."])
        fake.started.wait(1)
        s.reply("Pizza costs $14.00.", force=True)
        self.assertTrue(s.wait_idle(2))
        self.assertEqual(fake.spoken, ["First paragraph.", "Pizza costs $14.00."])
        s.stop()


if __name__ == "__main__":
    unittest.main()
