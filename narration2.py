# narration2.py - text-to-speech for the YOLO narrator (one clean design).
#
# How it works
#  - speak() BLOCKS until the sentence has finished playing. speaker.Speaker calls it
#    from its own background thread and relies on that to know when speech is busy.
#    (A single long-lived pyttsx3 engine is not used: on Windows, pyttsx3 2.99 goes
#    silent after the first runAndWait(); each later sentence returns in ~0.1 s.)
#    Do not call speak() directly from the YOLO or GUI thread (it would stall them);
#    use speaker.Speaker, or speak_async() below.
#  - Speech runs through the operating system's own tool, so it never goes silent after
#    the first announcement:
#        macOS   -> `say` (one process per sentence)
#        Windows -> one PowerShell + System.Speech process kept open for all sentences
#                   (falls back to one PowerShell process per sentence if it fails)
#        Linux   -> `espeak-ng` / `espeak` if installed, otherwise pyttsx3
#  - Speech can be interrupted (urgent=True or stop_speaking()). The pyttsx3 fallback cannot.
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
import queue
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
    worker = _worker
    if worker is not None:
        worker.stop()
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
# Normally one PowerShell process stays open (_SpeechWorker) and speaks each sentence it is
# sent, which saves ~0.5 s of PowerShell start-up per sentence. Speech runs asynchronously
# inside it, so "STOP" cancels mid-sentence. If the worker can't start or stops answering,
# each sentence falls back to its own PowerShell process (_say_windows_once).
_WORKER_SCRIPT = r"""
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding $false
Add-Type -AssemblyName System.Speech
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
if ($env:NARR_NULL -eq '1') { $s.SetOutputToNull() }
$in = New-Object System.IO.StreamReader([Console]::OpenStandardInput(), (New-Object System.Text.UTF8Encoding $false))
$prompt = $null
[Console]::Out.WriteLine('READY'); [Console]::Out.Flush()
$task = $in.ReadLineAsync()
while ($true) {
  if ($task.Wait(20)) {
    $line = $task.Result
    if ($line -eq $null) { break }
    $task = $in.ReadLineAsync()
    $f = $line.Split("`t", 4)
    if ($f[0] -eq 'STOP') { $s.SpeakAsyncCancelAll() }
    elseif ($f[0] -eq 'SAY' -and $f.Length -eq 4) {
      $s.SpeakAsyncCancelAll()
      try { $s.SelectVoiceByHints([Enum]::Parse([System.Speech.Synthesis.VoiceGender], $f[2])) } catch {}
      $s.Rate = [int]$f[1]
      $prompt = $s.SpeakAsync($f[3])
    }
  }
  if ($prompt -ne $null -and $prompt.IsCompleted) {
    [Console]::Out.WriteLine('DONE'); [Console]::Out.Flush(); $prompt = $null
  }
}
"""
WORKER_START_TIMEOUT = 15.0


class _SpeechWorker:
    """One long-lived PowerShell + System.Speech process. say() blocks until the sentence
    finishes or is stopped; stop() may be called from any thread."""

    def __init__(self, silent=False):
        env = os.environ.copy()
        env["NARR_NULL"] = "1" if silent else "0"
        self.proc = subprocess.Popen(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", _WORKER_SCRIPT],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, encoding="utf-8", bufsize=1, env=env,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.lines = queue.Queue()
        self.speaking = False
        self._write_lock = threading.Lock()
        threading.Thread(target=self._read, daemon=True).start()
        try:
            ready = self.lines.get(timeout=WORKER_START_TIMEOUT)
        except queue.Empty:
            ready = None
        if ready != "READY":
            self.close()
            raise RuntimeError("speech worker did not start")

    def _read(self):
        for line in self.proc.stdout:
            self.lines.put(line.strip())
        self.lines.put(None)               # process ended

    def _send(self, line):
        with self._write_lock:
            self.proc.stdin.write(line + "\n")
            self.proc.stdin.flush()

    def say(self, text, sapi_rate, gender):
        text = " ".join(text.split())      # no tabs or newlines inside the command
        self.speaking = True
        try:
            self._send(f"SAY\t{sapi_rate}\t{gender}\t{text}")
            # Generous limit (very slow speech is ~0.15 s per character)
            done = self.lines.get(timeout=5.0 + 0.25 * len(text))
        except queue.Empty:
            raise RuntimeError("speech worker stopped answering")
        finally:
            self.speaking = False
        if done != "DONE":
            raise RuntimeError("speech worker ended")

    def stop(self):
        if self.speaking:
            try:
                self._send("STOP")
            except Exception:
                pass

    def close(self):
        try:
            self.proc.kill()
        except Exception:
            pass


_worker = None
_worker_failed = False             # set once the worker can't be started: use the fallback
_worker_lock = threading.Lock()


def _get_worker():
    global _worker, _worker_failed
    with _worker_lock:
        if _worker is not None and _worker.proc.poll() is not None:
            _worker = None         # it exited; start a new one
        if _worker is None and not _worker_failed:
            try:
                _worker = _SpeechWorker()
            except Exception as e:
                _worker_failed = True
                print(f"[AUDIO ERROR]: speech worker unavailable, starting PowerShell per sentence ({e})")
        return _worker


def _drop_worker(worker):
    global _worker
    with _worker_lock:
        if _worker is worker:
            _worker = None
    worker.close()


def warm_up():
    """Starts the Windows speech worker ahead of the first sentence (call from a background
    thread at startup). Does nothing on other systems."""
    if _OS == "Windows":
        _get_worker()


_PS_SCRIPT = (
    "Add-Type -AssemblyName System.Speech;"
    "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer;"
    "try { $g = [Enum]::Parse([System.Speech.Synthesis.VoiceGender], $env:NARR_GENDER);"
    "$s.SelectVoiceByHints($g) } catch {};"
    "$s.Rate = [int]$env:NARR_RATE;"
    "$s.Speak($env:NARR_TEXT);"
)


def _say_windows_once(text, sapi_rate, gender):
    """Fallback: a fresh PowerShell process for this one sentence."""
    env = os.environ.copy()
    env["NARR_TEXT"] = text            # passed via env so quotes can't break it
    env["NARR_RATE"] = str(sapi_rate)
    env["NARR_GENDER"] = gender
    _run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", _PS_SCRIPT],
        env=env,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


def _say_windows(text, rate, voice_index):
    # Map words-per-minute (100-300) to SAPI rate (-10..10); 175 wpm ~ 0
    sapi_rate = max(-10, min(10, round((rate - 175) / 12.5)))
    gender = "Female" if voice_index == 1 else "Male"
    worker = _get_worker()
    if worker is not None:
        try:
            worker.say(text, sapi_rate, gender)
            return
        except Exception as e:
            print(f"[AUDIO ERROR]: {e}; restarting it")
            _drop_worker(worker)
    _say_windows_once(text, sapi_rate, gender)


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
        try:
            voices = engine.getProperty("voices") or []
        except Exception as e:   # still speak, with the default voice
            print(f"[AUDIO ERROR]: could not list voices, using the default voice ({e})")
            voices = []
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
