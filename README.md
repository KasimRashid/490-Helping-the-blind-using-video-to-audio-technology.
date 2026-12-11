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

# Running the Program

Program execute by running: python main.py

---

# Future Development Plans (work in progress)

## 1. Audio Narration

Detected objects will be converted into speech feedback.

Example:
Person detected ahead.
Chair detected on the right.

Possible implementation: pyttsx3 text to speech 

---

## 2. Object Position Detection

Feature that we read data that we have from detection and geomotry functions

Example outputs:
person left
chair center 20 cm
Red table right 

Example narration:
Chair is center 20 cm from your position. Red table right.
Person in front of you.

---

## 3. Picture mode???

We can still use an api but we should limit how it is used. An example where an api can be useful is when user presses describe button the camera captures the image and a api like Google or Azure can analyzes scene and we can use python to narrate the description of scene back to user. So basically we use the speed of the api to get the description then we use python to narrate in a timely manner.

Example narration:
A person takes a picture in the park
"You are in a park with a group of people talking, walking, biking, and the sky is clear blue."

---

# Menu Reader (prototype, GUI2.py)

Files: `reading_mode.py` (page crop + OCR lines with box and confidence), `menu.py` (item/price pairing and questions), `speaker.py` (answers play before background narration).

Setup (app environment, on top of `requirements.txt`): `.\venv\Scripts\python -m pip install pyttsx3 easyocr==1.7.2`. EasyOCR models download to `~/.EasyOCR` on first scan. `requirements.txt` is unchanged; these two are extra for the menu reader and speech.

If text-to-speech cannot start (for example no SAPI voices available), the GUI still opens and works without audio; the error is printed to the console.

### PaddleOCR comparison (separate environment)

PaddleOCR cannot share the app environment: its `paddlex` dependency pins OpenCV contrib 4.10 and `PyYAML<=6.0.2`, which conflict with `requirements.txt`, and installing everything together makes pip fall back to the old PaddleOCR 2.10. Use a second virtual environment (PowerShell; versions verified here):

```powershell
python -m venv venv-paddle
.\venv-paddle\Scripts\python -m pip install paddlepaddle==3.3.1 paddleocr==3.8.0
```

`reading_mode.py` sets `ocr_version="PP-OCRv5"`, `device="cpu"` and `enable_mkldnn=False` explicitly, because newer PaddleOCR 3.x releases default to a newer model and the default oneDNN CPU path can raise `NotImplementedError`.

The sample menus are generated in code (`tests/sample_menus.py`), so both environments score the same images. From the repository folder:

```powershell
.\venv\Scripts\python tests\test_ocr_samples.py --compare --engine easyocr
.\venv-paddle\Scripts\python tests\test_ocr_samples.py --compare --engine paddleocr
```

The GUI uses EasyOCR (`OCR_ENGINE = "easyocr"` in `GUI2.py`); PaddleOCR is for this comparison only.

Demo (PowerShell, app environment):
1. `.\venv\Scripts\python GUI2.py`
2. Click **OPEN MENU PHOTO** and pick a clear photo of one menu page (or point the camera at a page and click **SCAN CAMERA**).
3. Click **READ MENU**, pick an item and click **FIND PRICE**, or type a price (default 15) and click **WHAT'S UNDER**.

Prices that are unclear, missing, or line up with more than one item are skipped instead of guessed (including items with two prices such as `$12.00 / $18.00`). OCR's `S8.50` is read as `$8.50`. Prices are kept inside their own column. The last successful scan (text, boxes, confidence) is kept in memory with its menu; a failed scan keeps the previous one and says so.

Testing so far uses generated sample images, unit tests, and smoke checks that the live camera feed starts and that answers are dispatched to the speech engine; real menu photos and audible output have not been verified.

Tests: `.\venv\Scripts\python -m unittest discover tests`.

---