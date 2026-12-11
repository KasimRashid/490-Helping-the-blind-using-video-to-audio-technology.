# Made it Linux friendly
#
# The pyttsx3 engine is created lazily on one dedicated speech thread and only ever used
# there (a SAPI/COM engine must not be shared across threads). Importing this module does
# not touch the audio system, so the GUI still starts if text-to-speech is unavailable.

import sys
import threading
import queue
import time

COOLDOWN = 2                 # seconds before the same message may be repeated
last_message = ""
last_speak_time = 0

_state_lock = threading.Lock()
_jobs = queue.Queue()        # (text, rate, voice_index, done_event)
_thread = None

# Owned by the speech thread only
_engine = None
_voices = None
_unavailable = False


def make_sentence(labels):
    unique = sorted(list(set(labels)))
    if not unique: return "No objects detected"
    if len(unique) == 1: return f"{unique[0]} detected"
    return ", ".join(unique[:-1]) + f", and {unique[-1]} detected"


def _init_thread_com():
    # SAPI needs COM initialized on the thread that uses it
    if sys.platform != "win32":
        return
    try:
        import comtypes
        comtypes.CoInitialize()
    except Exception:
        pass


def _get_engine():
    global _engine, _unavailable
    if _engine is None and not _unavailable:
        try:
            import pyttsx3
            _engine = pyttsx3.init()
        except Exception as e:
            _unavailable = True
            print(f"[AUDIO ERROR]: text-to-speech unavailable, continuing without audio ({e})")
    return _engine


def _get_voices(engine):
    global _voices
    if _voices is None:
        try:
            _voices = list(engine.getProperty('voices') or [])
        except Exception as e:
            _voices = []
            print(f"[AUDIO ERROR]: could not list voices, using the default voice ({e})")
    return _voices


def _say(text, rate, voice_index):
    engine = _get_engine()
    if engine is None:
        return
    try:
        engine.setProperty('rate', rate)
    except Exception as e:
        print(f"[AUDIO ERROR]: {e}")
    # Voice 0 is usually male, 1 female; fall back to the default voice if unavailable
    voices = _get_voices(engine)
    if 0 <= voice_index < len(voices):
        try:
            engine.setProperty('voice', voices[voice_index].id)
        except Exception as e:
            print(f"[AUDIO ERROR]: {e}")
    try:
        engine.say(text)
        engine.runAndWait()
    except Exception as e:
        print(f"[AUDIO ERROR]: {e}")


def _speech_loop():
    _init_thread_com()
    while True:
        text, rate, voice_index, done = _jobs.get()
        try:
            _say(text, rate, voice_index)
        finally:
            done.set()


def _ensure_thread():
    global _thread
    if _thread is None or not _thread.is_alive():
        _thread = threading.Thread(target=_speech_loop, name="tts", daemon=True)
        _thread.start()


def speak(text, rate=160, voice_index=1, force=False):
    """Speaks text and returns when finished. force=True skips the repeat cooldown
    (for answers the user explicitly asked for)."""
    global last_message, last_speak_time
    with _state_lock:
        current_time = time.time()
        # Cooldown to prevent repeating the same narration
        if not force and text == last_message and (current_time - last_speak_time < COOLDOWN):
            return
        last_message = text
        last_speak_time = current_time
        _ensure_thread()
    done = threading.Event()
    _jobs.put((text, rate, voice_index, done))
    done.wait()
