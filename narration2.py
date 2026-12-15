# narration2.py - text-to-speech for the YOLO narrator (one clean design).
#
# How it works
#  - speak() BLOCKS until the sentence has finished playing. speaker.Speaker calls it
#    from its own background thread and relies on that to know when speech is busy.
#    Do not call speak() directly from the YOLO or GUI thread (it would stall them);
#    use speaker.Speaker, or speak_async() below.
#  - Speech runs through the operating system's own tool, launched fresh for each
#    sentence, so it never goes silent after the first announcement:
#        macOS   -> `say`
#        Windows -> PowerShell + System.Speech (built in)
#        Linux   -> `espeak-ng` / `espeak` if installed, otherwise pyttsx3
#  - Because macOS / Windows / espeak run as separate processes, speech can be
#    interrupted (urgent=True or stop_speaking()). The pyttsx3 fallback cannot.
#  - Routine narration: spoken only when the message changes, with MIN_GAP seconds
#    between sentences.
#  - urgent=True: skips MIN_GAP, interrupts what is playing, and the same warning
#    only repeats after URGENT_REPEAT_GAP seconds.
#  - force=True: skips every repeat/gap check (for answers the user asked for).
#
# Importing this module never touches the audio system, so the GUI still opens if
# text-to-speech is unavailable; errors are printed as [AUDIO ERROR] instead.

import os
import platform
import shutil
import subprocess
import threading
import time

MIN_GAP = 2.0             # seconds between two different routine announcements
URGENT_REPEAT_GAP = 5.0   # seconds before the same urgent warning repeats

_OS = platform.system()

_state_lock = threading.Lock()   # guards _last_message / _last_speak_time
_speak_lock = threading.Lock()   # only one sentence is spoken at a time
_proc_lock = threading.Lock()    # guards _current_proc
_current_proc = None

_last_message = ""
_last_speak_time = 0.0


def make_sentence(labels):
    unique = sorted(set(labels))
    if not unique:
        return "No objects detected"
    if len(unique) == 1:
        return f"{unique[0]} detected"
    if len(unique) == 2:
        return f"{unique[0]} and {unique[1]} detected"
    return ", ".join(unique[:-1]) + f", and {unique[-1]} detected"


# ---------------- process helpers (let us interrupt speech) ----------------
def _run(cmd, env=None, **kwargs):
    """Runs a speech command and remembers it so it can be interrupted.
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
    """Stops whatever is being spoken right now (macOS / Windows / espeak only)."""
    with _proc_lock:
        proc = _current_proc
        if proc is not None and proc.poll() is None:
            proc.was_interrupted = True
            try:
                proc.terminate()
            except Exception:
                pass


def stop_speaking():
    """Public: cut off the sentence that is playing right now."""
    _interrupt_current()


# ---------------- macOS ----------------
def _say_mac(text, rate, voice_index):
    voice = "Samantha" if voice_index == 1 else "Alex"
    code, interrupted = _run(["say", "-v", voice, "-r", str(int(rate)), text])
    if interrupted:
        return
    if code != 0:  # voice not installed -> system default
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


# ---------------- Linux ----------------
def _linux_espeak():
    return shutil.which("espeak-ng") or shutil.which("espeak")


def _say_espeak(exe, text, rate, voice_index):
    voice = "en+f3" if voice_index == 1 else "en+m3"
    _run([exe, "-v", voice, "-s", str(int(rate)), text])


def _say_pyttsx3(text, rate, voice_index):
    """Fallback. A fresh engine per sentence; this cannot be interrupted mid-sentence."""
    import pyttsx3  # imported here so a missing install only affects this fallback

    engine = pyttsx3.init()
    try:
        voices = engine.getProperty("voices") or []
        if 0 <= voice_index < len(voices):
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
        exe = _linux_espeak()
        if exe:
            _say_espeak(exe, text, rate, voice_index)
        else:
            _say_pyttsx3(text, rate, voice_index)


# ---------------- Public API ----------------
def speak(text, rate=160, voice_index=0, urgent=False, force=False):
    """Speaks text and returns when it has finished (or was interrupted).
    Returns True if it spoke, False if it was skipped.

    voice_index: 0 = male, 1 = female.
    urgent=True: ignores MIN_GAP, interrupts current speech; the same urgent text
                 repeats only after URGENT_REPEAT_GAP seconds.
    force=True:  skips all repeat/gap checks (answers the user asked for).
    """
    global _last_message, _last_speak_time

    if not text:
        return False

    now = time.time()
    with _state_lock:
        if not force:
            if urgent:
                if text == _last_message and now - _last_speak_time < URGENT_REPEAT_GAP:
                    return False
            elif text == _last_message or now - _last_speak_time < MIN_GAP:
                return False
        _last_message = text
        _last_speak_time = now

    if urgent:
        _interrupt_current()  # the lock below frees up as soon as it stops

    with _speak_lock:
        try:
            _speak_now(text, rate, voice_index)
        except Exception as e:
            print(f"[AUDIO ERROR]: {e}")
            return False

    # Count the gap from when speech ENDED, not when it started
    with _state_lock:
        _last_speak_time = time.time()
    return True


def speak_async(text, **kwargs):
    """Fire-and-forget for code that cannot block (e.g. the YOLO thread).
    Dropped if something is already being spoken, so narration never piles up."""
    if _speak_lock.locked() and not kwargs.get("urgent"):
        return False
    threading.Thread(target=speak, args=(text,), kwargs=kwargs, daemon=True).start()
    return True


# Quick self-test: python narration2.py
if __name__ == "__main__":
    print(make_sentence([]))
    print(make_sentence(["chair", "person", "chair"]))
    print(make_sentence(["person", "car", "dog"]))
    speak("Narration test", rate=160, voice_index=0)
