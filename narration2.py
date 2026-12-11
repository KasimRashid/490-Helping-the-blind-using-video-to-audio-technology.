# Made it Linux friendly
# 12/10/2026

import os
import platform
import queue
import subprocess
import threading
import time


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


def make_sentence(labels):
    unique = sorted(set(labels))
    if not unique:
        return "No objects detected"
    if len(unique) == 1:
        return f"{unique[0]} detected"
    if len(unique) == 2:
        return f"{unique[0]} and {unique[1]} detected"
    return ", ".join(unique[:-1]) + f", and {unique[-1]} detected"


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
