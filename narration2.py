# Made it Linux friendly
#
# The pyttsx3 engine is created lazily on one dedicated speech thread and only ever used
# there (a SAPI/COM engine must not be shared across threads). Importing this module does
# not touch the audio system, so the GUI still starts if text-to-speech is unavailable.

import sys
import threading
import queue
import time

import os
import platform

import subprocess






COOLDOWN = 2                 # seconds before the same message may be repeated
last_message = ""
last_speak_time = 0
# 12/10/2026



MIN_GAP = 2.0            # how long it takes for the AI to say any other sentence 
URGENT_REPEAT_GAP = 5.0  # seconds before the same urgent warning repeats
_OS = platform.system()

_queue = queue.Queue(maxsize=1)
_lock = threading.Lock()
_proc_lock = threading.Lock()
_current_proc = None
_last_message = ""
_last_speak_time = 0.0
_worker_started = False


_state_lock = threading.Lock()
_jobs = queue.Queue()        # (text, rate, voice_index, done_event)
_thread = None

# Owned by the speech thread only
_engine = None
_voices = None
_unavailable = False


def make_sentence(labels):
    unique = sorted(set(labels))
    if not unique:
        return "No objects detected"
    if len(unique) == 1:
        return f"{unique[0]} detected"
    if len(unique) == 2:
        return f"{unique[0]} and {unique[1]} detected"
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
# ---------------- process helper (lets us interrupt speech) --------------
def _run(cmd, env=None, **kwargs):
    """Run a speech command, remember it so it can be interrupted.
    Returns (returncode, was_interrupted)."""
    global _current_proc
    proc = subprocess.Popen(cmd, env=env, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, **kwargs)
    proc.was_interrupted = False
    with _proc_lock:
        _current_proc = proc
    proc.wait()
    with _proc_lock:
        if _current_proc is proc:
            _current_proc = None
    return proc.returncode, proc.was_interrupted


def _interrupt_current():
    """Stop whatever is being spoken right now (macOS / Windows only)."""
    with _proc_lock:
        proc = _current_proc
        if proc is not None and proc.poll() is None:
            proc.was_interrupted = True
            try:
                proc.terminate()
            except Exception:
                pass


# ---------------- macOS ----------------
def _say_mac(text, rate, voice_index):
    voice = "Samantha" if voice_index == 1 else "Alex"
    code, interrupted = _run(["say", "-v", voice, "-r", str(int(rate)), text])
    if interrupted:
        return
    if code != 0:  # voice not installed -> use system default
        _run(["say", "-r", str(int(rate)), text])


# ---------------- Windows ----------------
_PS_SCRIPT = (
    "Add-Type -AssemblyName System.Speech;"
    "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer;"
    "try { $g = [Enum]::Parse([System.Speech.Synthesis.VoiceGender], $env:NARR_GENDER);"
    "$s.SelectVoiceByHints($g) } catch {};"
    "$s.Rate = [int]$env:NARR_RATE;"
    "$s.Speak($env:NARR_TEXT);"
)


def _say_windows(text, rate, voice_index):
    # Map words-per-minute (100-300) to SAPI rate (-10..10); 175 wpm ~ 0
    sapi_rate = max(-10, min(10, round((rate - 175) / 12.5)))
    env = os.environ.copy()
    env["NARR_TEXT"] = text            # passed via env so quotes can't break it
    env["NARR_RATE"] = str(sapi_rate)
    env["NARR_GENDER"] = "Female" if voice_index == 1 else "Male"
    _run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", _PS_SCRIPT],
        env=env,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


# ---------------- Fallback (Linux etc.) ----------------
def _say_pyttsx3(text, rate, voice_index):
    # Note: this fallback cannot be interrupted mid-sentence.
    import pyttsx3

    engine = pyttsx3.init()
    try:
        voices = engine.getProperty("voices")
        if len(voices) > voice_index:
            engine.setProperty("voice", voices[voice_index].id)
        engine.setProperty("rate", rate)
        engine.say(text)
        engine.runAndWait()
    finally:
        try:
            engine.stop()
        except Exception:
            pass
        del engine


def _speak_now(text, rate, voice_index):
    if _OS == "Darwin":
        _say_mac(text, rate, voice_index)
    elif _OS == "Windows":
        _say_windows(text, rate, voice_index)
    else:
        _say_pyttsx3(text, rate, voice_index)


def _worker():
    while True:
        text, rate, voice_index = _queue.get()
        try:
            _speak_now(text, rate, voice_index)
        except Exception as e:
            print(f"[AUDIO ERROR]: {e}")


def speak(text, rate=160, voice_index=0, urgent=False):
    """Non-blocking. Queues text only if it is new and the gap has passed.

    urgent=True: ignores the normal 2s gap and interrupts current speech.
    The same urgent text is only repeated after URGENT_REPEAT_GAP seconds.
    """
    global _last_message, _last_speak_time, _worker_started

    now = time.time()
    with _lock:
        if not _worker_started:
            threading.Thread(target=_worker, daemon=True).start()
            _worker_started = True

        if urgent:
            if text == _last_message and now - _last_speak_time < URGENT_REPEAT_GAP:
                return
        elif text == _last_message or now - _last_speak_time < MIN_GAP:
            return

        _last_message = text
        _last_speak_time = now

    try:
        _queue.get_nowait()  # drop any stale pending message
    except queue.Empty:
        pass
    try:
        _queue.put_nowait((text, rate, voice_index))
    except queue.Full:
        pass

    if urgent:
        _interrupt_current()  # worker then moves on to the queued warning
