"""
priority.py - ranks detected items so important / close ones are spoken first.

Works on the list of dicts returned by location.describe_locations().
Each item has: label, horizontal, vertical, distance, area.

Usage:
    from priority import prioritize, urgent_message, set_focus

    items = describe_locations(result, names, w, h)
    items = prioritize(items)                 # re-sorted, best first
    alert = urgent_message(items)             # "Warning, car ahead, close" or None
    set_focus("chair, door")                  # user-chosen objects to boost
"""

# Higher = more important. Anything not listed gets DEFAULT_WEIGHT.
CLASS_WEIGHT = {
    "car": 3.0, "bus": 3.0, "truck": 3.0, "motorcycle": 3.0, "train": 3.0,
    "bicycle": 2.5, "person": 2.0, "dog": 2.0,
    "stop sign": 1.5, "traffic light": 1.5,
}
DEFAULT_WEIGHT = 1.0

DISTANCE_WEIGHT = {"close": 3.0, "nearby": 1.5, "far": 1.0}

# Objects that trigger a spoken "Danger!" warning (COCO class names; edit freely)
DANGEROUS = {"car", "bus", "truck", "motorcycle", "train", "bicycle", "knife", "scissors"}

# Farthest distance that still triggers a warning: "close", "nearby" or "far".
# "far" = warn whenever a dangerous object is seen at all.
# Change to "nearby" if warnings fire too often for distant objects.
DANGER_MAX_DISTANCE = "far"
DISTANCE_RANK = {"close": 0, "nearby": 1, "far": 2}

FOCUS_BOOST = 5.0     # multiplier for objects the user asked to prioritize
AHEAD_BOOST = 1.5     # objects directly in the user's path matter more

focus = set()         # e.g. {"chair", "door"}; read on every frame


def set_focus(text):
    """Set focus objects from a comma-separated string. Empty string clears it."""
    global focus
    focus = {w.strip().lower() for w in text.split(",") if w.strip()}


def score(item):
    s = CLASS_WEIGHT.get(item["label"], DEFAULT_WEIGHT) * DISTANCE_WEIGHT.get(item["distance"], 1.0)
    if item["label"].lower() in focus:
        s *= FOCUS_BOOST
    if item["horizontal"] == "ahead":
        s *= AHEAD_BOOST
    return s


def prioritize(items):
    """Add a 'score' to each item and return the list sorted highest first.
    Ties fall back to box area (bigger = nearer)."""
    for i in items:
        i["score"] = score(i)
    return sorted(items, key=lambda i: (i["score"], i["area"]), reverse=True)


def urgent_message(items):
    """Return a "Danger!" warning if a dangerous object is seen, else None.

    Names the most threatening one (closest first, then ahead of you), e.g.
    "Danger! car ahead, close". If there are more, adds "Also 2 more".
    """
    limit = DISTANCE_RANK[DANGER_MAX_DISTANCE]
    threats = [i for i in items
               if i["label"] in DANGEROUS
               and DISTANCE_RANK.get(i["distance"], 2) <= limit]
    if not threats:
        return None

    threats.sort(key=lambda i: (DISTANCE_RANK.get(i["distance"], 2),
                                i["horizontal"] != "ahead"))
    top = threats[0]
    msg = f"Danger! {top['label']} {top['horizontal']}, {top['distance']}"
    if len(threats) > 1:
        msg += f". Also {len(threats) - 1} more"
    return msg


# Quick self-test: python priority.py
if __name__ == "__main__":
    demo = [
        {"label": "chair", "horizontal": "ahead", "vertical": "", "distance": "nearby", "area": 9000},
        {"label": "person", "horizontal": "on your left", "vertical": "", "distance": "far", "area": 2000},
        {"label": "car", "horizontal": "ahead", "vertical": "", "distance": "close", "area": 90000},
    ]
    ranked = prioritize(demo)
    print([i["label"] for i in ranked])
    print(urgent_message(ranked))
    set_focus("chair")
    print([i["label"] for i in prioritize(demo)])