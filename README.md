# 490-Helping-the-visually-disabled-use-video-to-audio-technology

# What is YOLO Was

YOLO26 (You Only Look Once) the core object detection system.

For testing yolo26n is used but there are more powerful versions. just used this version to test if it works.

YOLO is a real-time computer vision model developed by Ultralytics that can detect multiple objects in a single image frame.

What it can offer:

- Real-time object detection
- High detection accuracy
- and it runs locally on computer


detect objects like:
- person
- chair
- car
- phone
- laptop
- bottle
- dog

---

# Current System Architecture

main.py
│
├── cam.py → camera input
│
├── detection.py →  object detection
│
└── geometry.py → spatial calculations

---

# Module Responsibilities (work in progress feel free to add or edit)

## main.py

Main program controller.

Responsibilities (work in progress):

- Start the application
- Coordinate camera and detection modules
- Manage narration logic

---

## cam.py

Responsibilities (work in progress):

- Open webcam using OpenCV
- Capture frames from the camera
- Send frames to the detection system

Main role:
frame capture

---

## detection.py

Responsibilities (work in progress):

- Run the YOLO model
- Detect objects inside each frame
- Return detected object labels

Potential Example output:
["person", "chair", "laptop"]
Detected object #: Laptop: color red
Detected object #: Pencil: color yellow

Main role:
use yolo26 version to map objects to labels

---

## geometry.py

Responsibilities (work in progress):

- Analyze object location
- Determine relative position to the user

Possible examples of outputs can be:
person → left side
chair → center
Distance of person: 20cm
Height: 2 in

Main role: 
we can calculate the position of object relative to the distance from the camera

---

# Current System

Currently the system performs the following:
cam.py --> YOLO object detection --> display detected objects

So that means Yolo works with the following:
- Camera input works
- YOLO detection works
- Real-time processing is possible

---

# Installation Instructions

## 1. Clone the repository command
git clone https://github.com/KasimRashid/490-Helping-the-blind-using-video-to-audio-technology..git
cd 490-Helping-the-blind-using-video-to-audio-technology.

---

## 2. Create a virtual environment (so we have same python environment)
python3 -m venv venv

---

## 3. Activate the virtual environment

### Mac / Linux
source venv/bin/activate

### Windows
venv\Scripts\activate

---

## 4. Install required libraries (so we have same packages)
pip install -r requirements.txt

This installs all required libraries for using yolo including:

- Ultralytics YOLO
- OpenCV
- PyTorch
- NumPy

---

## 5. Extra packages for speech and the document reader
pip install pyttsx3 easyocr==1.7.2

EasyOCR downloads its models to `~/.EasyOCR` on the first scan.

---

# Running the Program

Main app (camera, narration, document reader): `python GUI2.py`

Older entry points: `python main.py` (detection only), `python GUI.py` (needs `mysql-connector`).

Tests: `python -m unittest discover tests`

---

# Implemented Features (GUI2.py)

- **Object narration**: YOLO detections are spoken with side and distance ("Chair on your left, close."). `announcer.py` tracks objects across frames, so a still scene is announced once; only new objects, real moves and approaching objects are spoken. Box jitter, brief detection loss and duplicate boxes are ignored.
- **Hazard warnings**: nearby dangers (`priority.py`) are spoken first and interrupt routine narration, with slowly spaced reminders while they stay close.
- **Speech**: `narration2.py` keeps one Windows speech process running for fast replies (falls back to one PowerShell call per sentence; espeak on Linux). `speaker.py` plays one thing at a time: answers and reading come before background narration, and outdated narration is dropped.
- **Document Reader**: open an image or scan the camera, see the text, and hear it with READ TEXT. `document.py` keeps reading order (headings, paragraphs, columns, table rows).
- **Menu Tools (testing)**: Read Menu, Find Price and What's Under (`menu.py`). Unclear or ambiguous prices are skipped instead of guessed.
- **Interface**: resizable window, scrollable sidebar and text boxes, pause and narration toggles, voice speed and voice settings, colorblind theme.

Demo:
1. `python GUI2.py`
2. Click **▸ DOCUMENT READER** under the camera feed (closed by default).
3. Click **OPEN IMAGE** to pick a photo of a page, sign or label, or point the camera at it and click **SCAN CAMERA**.
4. Click **READ TEXT** to hear it; click **STOP READING** to stop.
5. Menus: open **▸ MENU TOOLS (TESTING)** inside the reader, then **READ MENU**, **FIND PRICE**, or **WHAT'S UNDER** (default $15).

If text-to-speech cannot start, the GUI still works without audio and prints the error.

---

# Future Development Plans (work in progress)

## 1. Picture mode???

We can still use an api but we should limit how it is used. An example where an api can be useful is when user presses describe button the camera captures the image and a api like Google or Azure can analyzes scene and we can use python to narrate the description of scene back to user. So basically we use the speed of the api to get the description then we use python to narrate in a timely manner.

Example narration:
A person takes a picture in the park
"You are in a park with a group of people talking, walking, biking, and the sky is clear blue."

---

# PaddleOCR comparison (optional, separate environment)

PaddleOCR conflicts with `requirements.txt` (its `paddlex` dependency pins OpenCV contrib 4.10 and `PyYAML<=6.0.2`), so it needs its own environment. The GUI uses EasyOCR; PaddleOCR is only for comparing OCR engines on the generated sample menus (`tests/sample_menus.py`).

```powershell
python -m venv venv-paddle
.\venv-paddle\Scripts\python -m pip install paddlepaddle==3.3.1 paddleocr==3.8.0
.\venv\Scripts\python tests\test_ocr_samples.py --compare --engine easyocr
.\venv-paddle\Scripts\python tests\test_ocr_samples.py --compare --engine paddleocr
```

`reading_mode.py` sets `ocr_version="PP-OCRv5"`, `device="cpu"` and `enable_mkldnn=False`, because newer PaddleOCR 3.x releases default to a newer model and the default oneDNN CPU path can raise `NotImplementedError`.
