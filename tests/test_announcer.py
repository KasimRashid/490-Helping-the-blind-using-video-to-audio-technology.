import math
import os
import random
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from announcer import Announcer
from location import get_distance, get_horizontal
from priority import prioritize

FPS = 10


def item(label, x, size, vertical="", y=0.5, h=None):
    """One YOLO object as location.describe_locations() gives it (frame 1 x 1).
    The box is upright: h tall (default half the frame) and as wide as its size needs."""
    h = h or max(0.5, math.sqrt(size))
    w = size / h
    return {"label": label, "x": x, "size": size, "area": size, "vertical": vertical,
            "horizontal": get_horizontal(x, 1.0), "distance": get_distance(size, 1.0),
            "box": (x - w / 2, y - h / 2, x + w / 2, y + h / 2)}


def run(scene, secs, ann=None, start=0.0, accept=lambda t: True, fps=FPS):
    """Feeds scene(t) -> items every frame. Returns [(t, text, urgent)] that were spoken.
    accept(t) says whether the speaker took the sentence (False = busy)."""
    ann = ann or Announcer()
    said = []
    for f in range(int(secs * fps)):
        t = round(start + f / fps, 3)
        text, urgent = ann.update(prioritize(scene(t)), t)
        if text and accept(t):
            ann.commit(t)
            said.append((t, text, urgent))
    return said


def texts(said):
    return [text for _, text, _ in said]


class StationaryJitterTests(unittest.TestCase):
    """Modelled on a real 60 s webcam recording of a still room (person at the desk, bed
    behind): box sizes swung 0.14-0.34 across the 'close' edge, the bed's centre and size
    jumped around, YOLO added a smaller second box inside the person and the bed, now and
    then the same box twice, and low-confidence frames dropped objects."""

    def webcam_scene(self, seed=1):
        rng = random.Random(seed)

        def scene(t):
            items = []
            px = rng.uniform(0.37, 0.48)
            if rng.random() > 0.01:
                items.append(item("person", px, rng.uniform(0.17, 0.34), "low", y=0.6, h=0.7))
            if rng.random() < 0.35:                      # upper body boxed again, inside the person
                items.append(item("person", px + rng.uniform(0, 0.03), rng.uniform(0.06, 0.09), "low", y=0.5, h=0.35))
            bed_x, bed_size = rng.uniform(0.52, 0.57), rng.uniform(0.38, 0.48)
            items.append(item("bed", bed_x, bed_size, "low", y=0.7))
            if rng.random() < 0.07:                      # same bed boxed twice
                items.append(item("bed", bed_x + 0.01, bed_size * 0.95, "low", y=0.7))
            if rng.random() < 0.07:                      # part of the bed boxed on its own
                items.append(item("bed", bed_x + 0.2, 0.06, "low", y=0.75))
            return items
        return scene

    def test_still_webcam_scene_is_said_once_in_60_seconds(self):
        for seed in range(5):
            said = run(self.webcam_scene(seed), 60, fps=30)
            self.assertEqual(len(said), 1, (seed, said))
            self.assertIn("Person ahead", said[0][1])
            self.assertIn("Bed ahead", said[0][1])

    def test_part_of_an_object_is_not_a_second_object(self):
        said = run(lambda t: [item("person", 0.42, 0.28, y=0.6), item("person", 0.5, 0.05, y=0.55)], 10)
        self.assertEqual(texts(said), ["Person ahead, close."])

    def test_size_jitter_across_the_close_edge_is_ignored(self):
        rng = random.Random(3)
        said = run(lambda t: [item("chair", 0.5, rng.uniform(0.18, 0.33))], 60, fps=30)
        self.assertEqual(len(said), 1, said)

    def test_brief_change_is_not_announced(self):
        # Swings to the left for 0.6 s (a lean or a bad frame run), then back: not a real move
        said = run(lambda t: [item("person", 0.1 if 5 <= t < 5.6 else 0.5, 0.1)], 15)
        self.assertEqual(texts(said), ["Person ahead, nearby."])

    def test_sustained_move_is_still_announced_quickly(self):
        said = run(lambda t: [item("person", 0.1 if t >= 5 else 0.5, 0.1)], 15)
        self.assertEqual(texts(said), ["Person ahead, nearby.", "Person now on your left, nearby."])
        self.assertLessEqual(said[1][0], 7.0)            # within about 2 s of moving


class AnnouncerTests(unittest.TestCase):
    def test_stationary_object_is_said_once(self):
        said = run(lambda t: [item("chair", 0.5, 0.1)], 30)
        self.assertEqual(texts(said), ["Chair ahead, nearby."])

    def test_new_object_is_said_and_old_one_is_not_repeated(self):
        said = run(lambda t: [item("chair", 0.5, 0.1)] + ([item("person", 0.15, 0.1)] if t >= 3 else []), 10)
        self.assertEqual(texts(said), ["Chair ahead, nearby.", "Person on your left, nearby."])

    def test_one_frame_flicker_is_ignored(self):
        said = run(lambda t: [item("chair", 0.5, 0.1)] if t in (1.0, 2.0, 2.1) else [], 5)
        self.assertEqual(said, [])

    def test_short_detection_loss_is_the_same_object(self):
        said = run(lambda t: [] if 3 <= t < 4.5 else [item("chair", 0.5, 0.1)], 10)
        self.assertEqual(len(said), 1)

    def test_object_gone_for_long_is_new_again(self):
        said = run(lambda t: [] if 3 <= t < 7 else [item("chair", 0.5, 0.1)], 10)
        self.assertEqual(texts(said), ["Chair ahead, nearby.", "Chair ahead, nearby."])

    def test_moving_object_is_said_when_it_changes_side(self):
        said = run(lambda t: [item("person", 0.5 if t < 4 else 0.15, 0.1)], 10)
        self.assertEqual(texts(said), ["Person ahead, nearby.", "Person now on your left, nearby."])

    def test_box_jitter_at_an_edge_is_ignored(self):
        # Centre flips across the left/ahead edge (1/3) and size across far/nearby (0.05) every frame
        said = run(lambda t: [item("chair", 0.32 if int(t * FPS) % 2 else 0.35,
                                   0.045 if int(t * FPS) % 3 else 0.055)], 20)
        self.assertEqual(len(said), 1)

    def test_slow_wobble_across_an_edge_is_ignored(self):
        # Each side of the edge holds longer than CONFIRM_SECS, but within the margin
        said = run(lambda t: [item("chair", 0.31 if int(t) % 2 else 0.36, 0.1)], 20)
        self.assertEqual(len(said), 1)

    def test_gradual_move_and_big_jump_are_the_same_object(self):
        glide = run(lambda t: [item("person", max(0.15, 0.5 - 0.2 * max(0, t - 3)), 0.1)], 10)
        jump = run(lambda t: [item("person", 0.5 if t < 4 else 0.9, 0.1)], 10)
        self.assertEqual(texts(glide), ["Person ahead, nearby.", "Person now on your left, nearby."])
        self.assertEqual(texts(jump), ["Person ahead, nearby.", "Person now on your right, nearby."])

    def test_duplicate_boxes_are_one_object(self):
        # YOLO26 sometimes returns the same box twice (seen on bus.jpg)
        scene = lambda t: [item("bus", 0.5, 0.49)] + ([item("bus", 0.5, 0.489)] if int(t * FPS) % 3 else [])
        said = run(scene, 30)
        self.assertEqual(texts(said), ["Danger! Bus ahead, close.", "Danger! Bus still ahead, close.",
                                       "Danger! Bus still ahead, close."])

    def test_flickering_far_person_does_not_swap_with_a_near_one(self):
        # Real boxes from bus.jpg: the far person drops out often, a duplicate box appears at times
        def scene(t):
            f = int(t * FPS)
            people = [item("person", 0.18, 0.107), item("person", 0.35, 0.065)]
            if f % 4:
                people.append(item("person", 0.04, 0.022))
            if f % 5 == 0:
                people.append(item("person", 0.35, 0.064))
            return people
        said = run(scene, 30)
        phrases = [p for text in texts(said) for p in text.rstrip(".").split(". ")]
        self.assertEqual(sorted(phrases), ["Person ahead, nearby", "Person on your left, far",
                                           "Person on your left, nearby"])
        self.assertTrue(all(t < 1 for t, _, _ in said), said)    # nothing repeated later

    def test_approaching_object_is_said_as_it_gets_closer(self):
        # Walks up to the chair over 6 s, then away again over 4 s
        size = lambda t: 0.02 * 20 ** (min(max(t - 2, 0), 6) / 6) / 20 ** (min(max(t - 10, 0), 4) / 4)
        said = run(lambda t: [item("chair", 0.2, size(t))], 15)
        self.assertEqual(texts(said), ["Chair on your left, far.", "Chair on your left, now nearby.",
                                       "Chair on your left, now close."])   # moving away is not said

    def test_dangerous_object_is_urgent_with_spaced_reminders(self):
        said = run(lambda t: [item("car", 0.5, 0.3)], 30)
        self.assertEqual(said[0][1:], ("Danger! Car ahead, close.", True))
        self.assertEqual(texts(said)[1:], ["Danger! Car still ahead, close."] * (len(said) - 1))
        self.assertFalse(any(urgent for _, _, urgent in said[1:]))   # reminders don't interrupt
        gaps = [round(b[0] - a[0], 1) for a, b in zip(said, said[1:])]
        self.assertEqual(gaps, [8.0, 16.0])             # the gap doubles each time

    def test_approaching_danger_interrupts_again(self):
        said = run(lambda t: [item("car", 0.5, 0.02 * 5 ** min(max(t - 3, 0), 1))], 6)   # closes in over 1 s
        self.assertEqual(said[-1][1:], ("Danger! Car ahead, now nearby.", True))

    def test_still_obstacle_is_not_repeated(self):
        # Only dangerous classes get reminders; a still chair or bed is said once
        said = run(lambda t: [item("chair", 0.5, 0.4), item("cup", 0.9, 0.01)], 60)
        self.assertEqual(texts(said), ["Chair ahead, close. Cup on your right, far."])

    def test_near_and_dangerous_objects_come_first(self):
        scene = [item("cup", 0.9, 0.01), item("bench", 0.1, 0.02), item("chair", 0.5, 0.4),
                 item("car", 0.1, 0.02)]
        said = run(lambda t: scene, 1)
        self.assertEqual(texts(said)[0], "Danger! Car on your left, far. Chair ahead, close. Bench on your left, far.")
        self.assertTrue(said[0][2])

    def test_same_objects_are_grouped(self):
        said = run(lambda t: [item("chair", 0.45, 0.1), item("chair", 0.55, 0.1)], 3)
        self.assertEqual(texts(said), ["2 chairs ahead, nearby."])

    def test_news_waits_while_speaker_is_busy(self):
        said = run(lambda t: [item("chair", 0.5, 0.1)], 6, accept=lambda t: t >= 3)
        self.assertEqual(said, [(3.0, "Chair ahead, nearby.", False)])

    def test_outdated_news_is_dropped_while_speaker_is_busy(self):
        # The person leaves before the speaker is free, so it is never announced
        scene = lambda t: [item("chair", 0.5, 0.1)] + ([item("person", 0.15, 0.1)] if 1 <= t < 2 else [])
        said = run(scene, 8, accept=lambda t: t < 0.5 or t >= 6)
        self.assertEqual(texts(said), ["Chair ahead, nearby."])


if __name__ == "__main__":
    unittest.main()
