"""
announcer.py - decides WHAT background narration is worth saying.

Instead of repeating the whole scene, it remembers each object across frames and only
speaks about:
  - a new object (seen steadily for CONFIRM_SECS, so one-frame flickers are ignored)
  - an object that moved to another side ("person now on your left, nearby")
  - an object that came closer ("chair ahead, now close")
  - a dangerous object (priority.DANGEROUS) that is still there, as a reminder with a
    growing gap (8, 16, 32 s, then every 60 s). Reminders never interrupt other speech;
    a new or approaching danger does.
Objects that stay put are not repeated. An object missing for less than LOST_SECS
(detection dropped out for a moment) is the same object when it comes back.
Box jitter is ignored: positions and sizes are smoothed over SMOOTH_SECS, a box must cross
a zone edge by a margin, and the change must hold for CHANGE_SECS. Extra boxes YOLO puts on
part of an object (a second, smaller "person" box inside the person) are dropped.

Usage (GUI2.py, once per YOLO frame):
    text, urgent = announcer.update(items, time.time())    # items from prioritize()
    if text and speaker.routine(text, ...):                 # or speaker.urgent(...)
        announcer.commit(now)                               # only what was really sent
If the speaker refuses (busy), nothing is marked as said; the next frame works it out
again from what is visible then, so outdated news is dropped instead of queued.
"""

import math

from location import CLOSE_RATIO, LEFT_LIMIT, NEARBY_RATIO, RIGHT_LIMIT
from priority import DANGER_MAX_DISTANCE, DANGEROUS, DISTANCE_RANK, score

SIDES = ("on your left", "ahead", "on your right")
DISTANCES = ("far", "nearby", "close")    # index grows as the object gets closer

CONFIRM_SECS = 0.5         # a new object must be seen this long...
MIN_HITS = 3               # ...and a new object must be seen in this many frames in a row
STREAK_GAP = 0.5           # a new object missing longer than this starts its count again
LOST_SECS = 3.0            # missing for less than this = the same object when it returns
MATCH_DIST = 0.25          # max sideways move (share of frame width) between frames
MATCH_SIZE = 2.0           # max change in box size (either way) between frames
DUP_X, DUP_SIZE = 0.03, 1.2   # same label this close in place and size = one object
                              # (YOLO sometimes returns the same box twice)
INSIDE = 0.6               # a box this much inside a bigger box of the same label is part of it
PART_SIZE = 0.6            # ...when it is also this much smaller than that object
SMOOTH_SECS = 0.5          # position and size are averaged over about this long
CHANGE_SECS = 1.0          # a new side or distance must hold this long to be announced
SIDE_MARGIN = 0.08         # x must pass a left/ahead/right edge by this much
SIZE_MARGIN = 1.4          # box size must pass a distance edge by this factor
MAX_EVENTS = 3             # most objects in one sentence
REMIND_DANGER_SECS = 8.0       # first reminder for a dangerous object still close or nearby
REMIND_DANGER_FAR_SECS = 20.0  # first reminder for a dangerous object still there but far
REMIND_MAX_SECS = 60.0         # the gap doubles after each reminder, up to this

_PLURALS = {"person": "people", "knife": "knives", "mouse": "mice", "skis": "skis",
            "scissors": "scissors", "sheep": "sheep"}


def _side(x, current=None):
    raw = 0 if x < LEFT_LIMIT else 2 if x > RIGHT_LIMIT else 1
    if current is None:
        return raw
    # Keep the current side while x is within SIDE_MARGIN of it
    return current if _side(x - SIDE_MARGIN) <= current <= _side(x + SIDE_MARGIN) else raw


def _distance(size, current=None):
    raw = 2 if size >= CLOSE_RATIO else 1 if size >= NEARBY_RATIO else 0
    if current is None:
        return raw
    return current if _distance(size / SIZE_MARGIN) <= current <= _distance(size * SIZE_MARGIN) else raw


def _plural(label, n):
    if n == 1:
        return label
    if label in _PLURALS:
        return f"{n} {_PLURALS[label]}"
    return f"{n} {label}{'es' if label.endswith(('s', 'x', 'ch', 'sh')) else 's'}"


def _size_change(a, b):
    return abs(math.log(max(a, 1e-6) / max(b, 1e-6)))


def _inside(small, big):
    """Share of box `small` (x0, y0, x1, y1) that lies inside box `big`."""
    w = min(small[2], big[2]) - max(small[0], big[0])
    h = min(small[3], big[3]) - max(small[1], big[1])
    area = (small[2] - small[0]) * (small[3] - small[1])
    return w * h / area if w > 0 and h > 0 and area > 0 else 0.0


def _without_duplicates(items):
    """Drops repeated boxes of one object: the same box twice, or a part of it (biggest kept)."""
    kept = []
    for item in sorted(items, key=lambda i: -i["size"]):
        same = [k for k in kept if k["label"] == item["label"]]
        if any(abs(k["x"] - item["x"]) < DUP_X and _size_change(k["size"], item["size"]) < math.log(DUP_SIZE)
               for k in same):
            continue
        if "box" in item and any("box" in k and _inside(item["box"], k["box"]) >= INSIDE for k in same):
            continue
        kept.append(item)
    return kept


class _Track:
    def __init__(self, item, now):
        self.label = item["label"]
        self.x, self.size = item["x"], item["size"]           # smoothed: decide side / distance
        self.raw_x, self.raw_size = item["x"], item["size"]   # last box seen: match next frame
        self.box = item.get("box")
        self.side, self.dist = _side(item["x"]), _distance(item["size"])
        self.vertical = item.get("vertical", "")
        self.first_seen = self.last_seen = now   # first_seen restarts after a gap (STREAK_GAP)
        self.hits = 1
        self.pending, self.pending_since = None, now   # change seen but not yet confirmed
        self.said, self.said_at = None, None            # (side, dist) last announced
        self.reminders = 0                              # reminders since the last real news

    def update(self, item, now):
        if self.said is None and now - self.last_seen > STREAK_GAP:
            self.first_seen, self.hits = now, 0     # not seen steadily yet: start again
        self.hits += 1
        # Smooth over about SMOOTH_SECS, whatever the frame rate (a long gap resets it)
        k = 1 - math.exp(-max(now - self.last_seen, 0.0) / SMOOTH_SECS)
        self.x += k * (item["x"] - self.x)
        self.size *= math.exp(k * math.log(max(item["size"], 1e-6) / max(self.size, 1e-6)))
        self.raw_x, self.raw_size = item["x"], item["size"]
        self.box = item.get("box")
        self.last_seen = now
        self.vertical = item.get("vertical", "")
        seen = (_side(self.x, self.side), _distance(self.size, self.dist))
        if seen == (self.side, self.dist):
            self.pending = None
        elif seen != self.pending:
            self.pending, self.pending_since = seen, now
        elif now - self.pending_since >= CHANGE_SECS:
            (self.side, self.dist), self.pending = seen, None

    def dangerous(self):
        return (self.label in DANGEROUS
                and DISTANCE_RANK[DISTANCES[self.dist]] <= DISTANCE_RANK[DANGER_MAX_DISTANCE])

    def reminder_secs(self):
        if not self.dangerous():
            return None
        first = REMIND_DANGER_SECS if self.dist > 0 else REMIND_DANGER_FAR_SECS
        return min(first * 2 ** self.reminders, REMIND_MAX_SECS)

    def event(self, now):
        """What is worth saying about this object now: 'new', 'moved', 'closer', 'still' or None."""
        if now - self.first_seen < CONFIRM_SECS or self.hits < MIN_HITS:
            return None
        if self.said is None:
            return "new"
        said_side, said_dist = self.said
        if self.side != said_side:
            return "moved"
        if self.dist > said_dist:
            return "closer"
        if self.dist < said_dist:          # moved away: remember quietly
            self.said = (self.side, self.dist)
        remind = self.reminder_secs()
        if remind is not None and now - self.said_at >= remind:
            return "still"
        return None

    def phrase(self, kind):
        side, dist = SIDES[self.side], DISTANCES[self.dist]
        if kind == "moved":
            return f"now {side}, {dist}"
        if kind == "closer":
            return f"{side}, now {dist}"
        if kind == "still":
            return f"still {side}, {dist}"
        return f"{side}{', ' + self.vertical if self.vertical else ''}, {dist}"


class Announcer:
    def __init__(self):
        self.tracks = []
        self._pending = []        # tracks in the last sentence returned by update()

    def _match(self, items, now):
        # Same label, similar size; cost = sideways move plus size change
        pairs = sorted(
            (abs(t.raw_x - item["x"]) + 0.25 * _size_change(t.raw_size, item["size"]), ti, ii)
            for ti, t in enumerate(self.tracks) for ii, item in enumerate(items)
            if t.label == item["label"] and abs(t.raw_x - item["x"]) <= MATCH_DIST
            and _size_change(t.raw_size, item["size"]) <= math.log(MATCH_SIZE))
        used_t, used_i = set(), set()
        for _, ti, ii in pairs:
            if ti not in used_t and ii not in used_i:
                used_t.add(ti)
                used_i.add(ii)
                self.tracks[ti].update(items[ii], now)
        # Leftovers: an object that jumped further (fast move or slow frames) is still the
        # same object if one with its label was seen recently and is not matched yet
        for ii, item in enumerate(items):
            if ii in used_i:
                continue
            free = [ti for ti, t in enumerate(self.tracks)
                    if ti not in used_t and t.label == item["label"]
                    and _size_change(t.raw_size, item["size"]) <= math.log(MATCH_SIZE)]
            if free:
                ti = min(free, key=lambda k: abs(self.tracks[k].raw_x - item["x"]))
                used_t.add(ti)
                self.tracks[ti].update(item, now)
            else:
                used_t.add(len(self.tracks))
                self.tracks.append(_Track(item, now))
        self.tracks = [t for t in self.tracks if now - t.last_seen <= LOST_SECS]

    def _part_of_known(self, item, now):
        """A much smaller box inside an object seen a moment ago is part of it (YOLO boxes the
        upper body as its own "person" now and then) and must not take over or add an object."""
        return "box" in item and any(
            t.label == item["label"] and t.box is not None and now - t.last_seen <= STREAK_GAP
            and item["size"] < PART_SIZE * t.size and _inside(item["box"], t.box) >= INSIDE
            for t in self.tracks)

    def update(self, items, now):
        """Takes this frame's items (location.describe_locations + priority.prioritize).
        Returns (sentence, urgent) or (None, False) when there is nothing new to say."""
        self._match([i for i in _without_duplicates(items) if not self._part_of_known(i, now)], now)
        events = []
        for t in self.tracks:
            if t.last_seen != now:          # not visible in this frame
                continue
            kind = t.event(now)
            if kind:
                importance = score({"label": t.label, "distance": DISTANCES[t.dist],
                                    "horizontal": SIDES[t.side]})
                events.append((t.dangerous(), kind != "still", importance, t, kind))
        events.sort(key=lambda e: e[:3], reverse=True)
        chosen = events[:MAX_EVENTS]
        self._pending = [(e[3], e[4]) for e in chosen]
        if not chosen:
            return None, False

        # Same kind of news about the same label in the same place is said once: "2 chairs ahead"
        groups = {}
        for danger, _, _, t, kind in chosen:
            groups.setdefault((t.label, kind, t.phrase(kind)), []).append(danger)
        parts = []
        for (label, _, phrase), dangers in groups.items():
            text = f"{_plural(label, len(dangers))} {phrase}"
            parts.append(("Danger! " if any(dangers) else "") + text[0].upper() + text[1:])
        # Only news about a danger interrupts other speech; a reminder waits its turn
        urgent = any(danger and kind != "still" for danger, _, _, _, kind in chosen)
        return ". ".join(parts) + ".", urgent

    def commit(self, now):
        """Marks the objects in the last sentence from update() as said."""
        for t, kind in self._pending:
            t.said, t.said_at = (t.side, t.dist), now
            t.reminders = t.reminders + 1 if kind == "still" else 0
        self._pending = []
