# Self-made sample menus for tests and the OCR comparison (no real menu photos are used).
# Each sample: rows of (column, item name, price text or None). Rendered with OpenCV.

import cv2
import numpy as np

FONT = cv2.FONT_HERSHEY_SIMPLEX

SAMPLES = {
    "single_column": {
        "columns": 1,
        "title": "CAFE LUNCH",
        "rows": [
            (0, "Tomato Soup", "6.50"),
            (0, "Caesar Salad", "9.25"),
            (0, "Cheeseburger", "13.99"),
            (0, "Grilled Salmon", "21.00"),
            (0, "Iced Tea", "3.00"),
        ],
    },
    "two_column": {
        "columns": 2,
        "title": "DINER MENU",
        "rows": [
            (0, "Pancakes", "8.50"), (1, "Club Sandwich", "12.75"),
            (0, "Omelette", "10.25"), (1, "Steak Frites", "24.00"),
            (0, "French Toast", "9.00"), (1, "Veggie Wrap", "11.50"),
            (0, "Coffee", "2.75"), (1, "Lemonade", "4.25"),
        ],
    },
    # Pizza has two sizes (ambiguous), Daily Special has no price: both must be skipped
    "ambiguous": {
        "columns": 1,
        "title": "PIZZA HOUSE",
        "rows": [
            (0, "Garlic Bread", "5.50"),
            (0, "Pizza", ("12.00", "18.00")),
            (0, "Daily Special", None),
            (0, "Tiramisu", "7.25"),
        ],
    },
}


def expected_pairs(name):
    """Ground truth: {item: price} for rows with exactly one price."""
    return {item: float(p) for _, item, p in SAMPLES[name]["rows"] if isinstance(p, str)}


def render(name, scale=1.1):
    spec = SAMPLES[name]
    width = 600 * spec["columns"] + 80
    img = np.full((900, width, 3), 255, np.uint8)
    cv2.putText(img, spec["title"], (40, 80), FONT, 1.6, (0, 0, 0), 3, cv2.LINE_AA)
    row_y = {0: 170, 1: 170}
    for col, item, price in spec["rows"]:
        x0 = 40 + col * 600
        y = row_y[col]
        cv2.putText(img, item, (x0, y), FONT, scale, (0, 0, 0), 2, cv2.LINE_AA)
        prices = (price,) if isinstance(price, str) else (price or ())
        right = x0 + 540
        for p in reversed(prices):  # right-aligned, spaced apart
            (tw, _), _ = cv2.getTextSize(p, FONT, scale, 2)
            cv2.putText(img, p, (right - tw, y), FONT, scale, (0, 0, 0), 2, cv2.LINE_AA)
            right -= tw + 50
        row_y[col] += 90
    return img
