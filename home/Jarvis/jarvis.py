#!/usr/bin/env python3
"""
Jarvis - A lightweight personal assistant for Arch Linux / Hyprland.
Animated circular Tkinter UI + offline voice input (Vosk) + espeak-ng TTS.

Highlights:
  - Smart answers (Wikipedia / DuckDuckGo instant answers, weather, math, time/date)
  - Conversation context and follow-ups
  - Opens apps via .desktop entries, shortcuts for popular sites
  - Plays music on YouTube Music and videos on YouTube
  - Volume control, timers, screenshots, system status, power actions (confirmed)
  - Streaming voice input tuned for Indian English (Vosk en-in model, 8 kHz),
    silence detection, mic picker, accent-aware auto word correction
  - Stays well under 2 GB RAM (no local LLM, only small Vosk model)

Run with:  /home/archanvay/Jarvis/run.sh
"""

import glob
import json
import math
import os
import queue
import re
import select
import shlex
import shutil
import subprocess
import threading
import time
import urllib.request
import webbrowser
from array import array
from collections import deque
from datetime import datetime
from urllib.parse import quote_plus

import tkinter as tk
from tkinter import font as tkfont


APP_NAME = "Jarvis"
SETTINGS_PATH = os.path.expanduser("~/.config/jarvis/settings.json")

BG = "#050b12"
PANEL = "#0b1622"
CYAN = "#39d7ff"
CYAN_DIM = "#1a6f85"
CYAN_GLOW = "#8ff0ff"
TEXT = "#d8f7ff"
MUTED = "#7fb6c7"
ACCENT = "#00ffaa"
WARN = "#ffb86b"

STATE_COLORS = {
    "idle": {"ring": CYAN, "arc": CYAN_DIM, "core": "#1fd6ff", "glow": "#0f3f52", "accent": "#39d7ff"},
    "thinking": {"ring": "#b98bff", "arc": "#5a3f8f", "core": "#c9a4ff", "glow": "#2d1f4f", "accent": "#d7b3ff"},
    "listening": {"ring": "#ffb347", "arc": "#8a5a1f", "core": "#ffd27a", "glow": "#4a3010", "accent": "#ffcf7d"},
    "speaking": {"ring": "#35ffb2", "arc": "#1f8a62", "core": "#7dffd0", "glow": "#104a38", "accent": "#8dffcd"},
}

SITE_SHORTCUTS = {
    "youtube": "https://www.youtube.com/",
    "youtube music": "https://music.youtube.com/",
    "yt music": "https://music.youtube.com/",
    "google": "https://www.google.com/",
    "gmail": "https://mail.google.com/",
    "maps": "https://maps.google.com/",
    "google maps": "https://maps.google.com/",
    "github": "https://github.com/",
    "reddit": "https://www.reddit.com/",
    "twitter": "https://twitter.com/",
    "x": "https://x.com/",
    "instagram": "https://www.instagram.com/",
    "facebook": "https://www.facebook.com/",
    "whatsapp": "https://web.whatsapp.com/",
    "spotify": "https://open.spotify.com/",
    "chatgpt": "https://chatgpt.com/",
    "wikipedia": "https://www.wikipedia.org/",
    "netflix": "https://www.netflix.com/",
    "amazon": "https://www.amazon.in/",
    "flipkart": "https://www.flipkart.com/",
    "linkedin": "https://www.linkedin.com/",
    "stackoverflow": "https://stackoverflow.com/",
}

HELP_TEXT = (
    "I can answer questions like 'what is quantum computing' or 'who is Ada Lovelace', "
    "tell you the weather ('weather in Delhi'), set timers ('set a timer for 5 minutes'), "
    "control volume ('volume up', 'set volume to 40', 'mute'), check status ('battery', "
    "'memory usage', 'uptime'), take screenshots, remember your name, and help with power "
    "actions. You can also chain requests like 'open firefox and play lofi on youtube music'. "
    "I can open apps ('open firefox', 'open terminal', 'open files'), play music "
    "('play lofi on youtube music'), play videos ('play interstellar trailer on youtube'), and "
    "search the web. Press MIC to talk, or ask 'help' anytime."
)

LOCAL_FACTS = {
    "linux": "Linux is an open-source operating system kernel, widely used in servers, desktops, and embedded systems.",
    "arch linux": "Arch Linux is a lightweight, rolling-release Linux distribution focused on simplicity and user control.",
    "python": "Python is a popular, easy-to-read programming language used for web development, automation, AI, and more.",
    "python programming language": "Python is a popular, easy-to-read programming language used for web development, automation, AI, and more.",
    "artificial intelligence": "Artificial intelligence is software that can perform tasks that usually require human intelligence.",
    "ai": "Artificial intelligence is software that can perform tasks that usually require human intelligence.",
    "jarvis": "I am Jarvis, your local personal assistant. I can answer questions, open apps, play media, and help with common desktop tasks.",
    "elon musk": "Elon Musk is a technology entrepreneur known for leading companies such as Tesla and SpaceX.",
    "world wide web": "The World Wide Web is the system of interlinked hypertext documents and applications accessed over the Internet.",
}

GENERIC_QA = {
    "how are you": "I am fully operational and ready to assist you.",
    "what is your purpose": "My purpose is to help you with questions and tasks like opening apps, playing media, and managing this system.",
    "how old are you": "I don't have an age like humans, but I am ready to help right now.",
}


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

def _run_cmd(cmd, timeout=6):
    """Run a command and return (returncode, stdout, stderr)."""
    try:
        r = subprocess.run(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, timeout=timeout, check=False,
        )
        return r.returncode, (r.stdout or "").strip(), (r.stderr or "").strip()
    except Exception as e:
        return 1, "", str(e)


def _http_get(url, timeout=6, headers=None):
    hdrs = {"User-Agent": "JarvisAssistant/1.0 (Arch Linux personal assistant)"}
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, headers=hdrs)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="ignore")


def _http_json(url, timeout=6):
    try:
        return json.loads(_http_get(url, timeout=timeout))
    except Exception:
        return None


def _http_text(url, timeout=8):
    try:
        return _http_get(url, timeout=timeout)
    except Exception:
        return ""


def _rms(data: bytes) -> float:
    """RMS amplitude of raw s16le mono PCM."""
    try:
        n = len(data) // 2
        if n <= 0:
            return 0.0
        a = array("h")
        a.frombytes(data[: n * 2])
        return math.sqrt(sum(x * x for x in a) / n)
    except Exception:
        return 0.0


def _trim_sentences(text: str, max_chars: int = 300, max_sentences: int = 3) -> str:
    text = re.sub(r"\s+", " ", text or "").strip()
    if not text:
        return ""
    sentences = re.split(r"(?<=[.!?])\s+", text)
    out = ""
    for s in sentences[:max_sentences]:
        if out and len(out) + 1 + len(s) > max_chars:
            break
        out = (out + " " + s).strip()
    if not out:
        out = text[:max_chars]
    if len(out) > max_chars + 40:
        out = out[:max_chars].rsplit(" ", 1)[0] + "..."
    return out


def _fmt_duration(seconds: float) -> str:
    seconds = int(max(0, seconds))
    d, rem = divmod(seconds, 86400)
    h, rem = divmod(rem, 3600)
    m, s = divmod(rem, 60)
    parts = []
    if d:
        parts.append(f"{d} day{'s' if d != 1 else ''}")
    if h:
        parts.append(f"{h} hour{'s' if h != 1 else ''}")
    if m:
        parts.append(f"{m} minute{'s' if m != 1 else ''}")
    if not parts:
        parts.append(f"{s} second{'s' if s != 1 else ''}")
    return ", ".join(parts)


_NUMBER_WORDS = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
    "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12,
    "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16, "seventeen": 17,
    "eighteen": 18, "nineteen": 19, "twenty": 20, "thirty": 30, "forty": 40,
    "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90,
}


def _words_to_numbers(text: str) -> str:
    """Convert simple spoken number words ('twenty five', 'five hundred') to digits."""
    if not text:
        return text
    words = text.split()
    out = []
    i = 0
    while i < len(words):
        w = words[i]
        lw = w.lower().strip(".,!?")
        if lw in _NUMBER_WORDS:
            val = _NUMBER_WORDS[lw]
            j = i + 1
            # combine tens + ones: "twenty five" -> 25
            if val >= 20 and val % 10 == 0 and j < len(words):
                lw2 = words[j].lower().strip(".,!?")
                if lw2 in _NUMBER_WORDS and 1 <= _NUMBER_WORDS[lw2] <= 9:
                    val += _NUMBER_WORDS[lw2]
                    j += 1
            # combine "five hundred" -> 500, "five hundred twenty" -> 520
            if j < len(words) and words[j].lower().strip(".,!?") in ("hundred", "hundreds"):
                val *= 100
                j += 1
                if j < len(words):
                    lw3 = words[j].lower().strip(".,!?")
                    if lw3 in _NUMBER_WORDS and _NUMBER_WORDS[lw3] < 100:
                        rest = _NUMBER_WORDS[lw3]
                        k = j + 1
                        if rest >= 20 and rest % 10 == 0 and k < len(words):
                            lw4 = words[k].lower().strip(".,!?")
                            if lw4 in _NUMBER_WORDS and 1 <= _NUMBER_WORDS[lw4] <= 9:
                                rest += _NUMBER_WORDS[lw4]
                                k += 1
                        val += rest
                        j = k
            suffix = ""
            tail = w[len(w.rstrip(".,!?")):] if w.rstrip(".,!?") else ""
            if tail and tail not in ("",):
                suffix = tail
            out.append(str(val) + suffix)
            i = j
            continue
        out.append(w)
        i += 1
    return " ".join(out)


def _model_sample_rate(model_path: str) -> int:
    """Read the expected sample frequency from a Vosk model's mfcc.conf."""
    try:
        with open(os.path.join(model_path, "conf", "mfcc.conf"), encoding="utf-8", errors="ignore") as f:
            m = re.search(r"--sample-frequency=(\d+)", f.read())
            if m:
                return int(m.group(1))
    except Exception:
        pass
    return 16000


# ---------------------------------------------------------------------------
# Assistant brain
# ---------------------------------------------------------------------------

class JarvisAssistant:
    def __init__(self):
        self.running = True
        self._vosk_model = None
        self._vosk_rate = 16000
        self.voice_model_label = ""
        self._vosk_lock = threading.Lock()
        self._speech_lock = threading.Lock()
        self._speech_procs = []
        self._timers_lock = threading.Lock()
        self._timers = []
        self._cancel_listen = threading.Event()
        self._desktop_entries = None
        self.settings = self._load_settings()
        self.context = {
            "last_subject": "",
            "last_topic": "",
            "last_user": "",
            "last_reply": "",
            "history": [],
            "user_name": "",
            "pending_action": None,
        }

    # ---------------- settings ----------------

    def _load_settings(self):
        try:
            with open(SETTINGS_PATH, encoding="utf-8") as f:
                d = json.load(f)
            return d if isinstance(d, dict) else {}
        except Exception:
            return {}

    def save_settings(self, **updates):
        self.settings.update(updates)
        try:
            os.makedirs(os.path.dirname(SETTINGS_PATH), exist_ok=True)
            with open(SETTINGS_PATH, "w", encoding="utf-8") as f:
                json.dump(self.settings, f, indent=2)
        except Exception:
            pass

    def reset_context(self):
        keep_name = self.context.get("user_name", "")
        self.context = {
            "last_subject": "",
            "last_topic": "",
            "last_user": "",
            "last_reply": "",
            "history": [],
            "user_name": keep_name,
            "pending_action": None,
        }

    # ---------------- voice model / microphones ----------------

    def _get_vosk_model(self):
        if self._vosk_model is not None:
            return self._vosk_model
        with self._vosk_lock:
            if self._vosk_model is not None:
                return self._vosk_model
            try:
                from vosk import Model
            except Exception:
                return None
            base = os.path.dirname(os.path.abspath(__file__))
            candidates = []
            models_dir = os.path.join(base, "models")
            if os.path.isdir(models_dir):
                pref = (self.settings.get("voice_model") or "").strip().lower()
                for name in sorted(os.listdir(models_dir)):
                    p = os.path.join(models_dir, name)
                    if os.path.isdir(p) and name.startswith("vosk-model"):
                        low = name.lower()
                        # Prefer the Indian-English model for Indian accents,
                        # then US English, then other English, then anything else.
                        if "en-in" in low or "en_in" in low or "indian" in low:
                            priority = 0
                        elif "en-us" in low or "en_us" in low:
                            priority = 1
                        elif "en" in low:
                            priority = 2
                        else:
                            priority = 5
                        if pref and (pref == low or pref in low):
                            priority = -1
                        candidates.append((priority, p))
            candidates.sort(key=lambda x: x[0])
            paths = [p for _, p in candidates] + [
                os.path.join(base, "model"),
                os.path.join(base, "vosk-model"),
            ]
            for p in paths:
                if os.path.isdir(p):
                    try:
                        self._vosk_model = Model(p)
                        self._vosk_rate = _model_sample_rate(p)
                        self.voice_model_label = os.path.basename(p)
                        return self._vosk_model
                    except Exception:
                        continue
            return None

    def list_microphones(self) -> list[dict]:
        """Return available input sources (microphones), excluding monitor sources."""
        sources = []
        rc, out, _ = _run_cmd(["pactl", "list", "short", "sources"], timeout=3)
        if rc == 0:
            for line in out.splitlines():
                parts = line.split("\t")
                if len(parts) < 2:
                    continue
                name = parts[1].strip()
                if "monitor" in name.lower():
                    continue
                sources.append({"name": name, "description": name})
        # friendly descriptions
        rc, out, _ = _run_cmd(["pactl", "list", "sources"], timeout=3)
        if rc == 0:
            desc_map = {}
            for block in out.split("Source #"):
                nm = re.search(r"Name:\s*(.+)", block)
                dm = re.search(r"Description:\s*(.+)", block)
                if nm and dm:
                    desc_map[nm.group(1).strip()] = dm.group(1).strip()
            for s in sources:
                if s["name"] in desc_map:
                    s["description"] = desc_map[s["name"]]
        return sources

    def cancel_listening(self):
        self._cancel_listen.set()

    def listen(self, max_seconds: float = 16.0, wait_speech: float = 7.0,
               silence_end: float = 1.2, device: str | None = None,
               on_partial=None) -> tuple[bool, str]:
        """Stream from microphone, auto-detect speech/silence, transcribe with Vosk.

        Tuned for Indian-accented English: prefers the Indian-English Vosk model,
        records at the model's native sample rate, and uses both energy VAD and
        Vosk partial hypotheses to detect speech and pauses.
        """
        model = self._get_vosk_model()
        if model is None:
            return False, "Voice input model is not available. Run Jarvis with run.sh (venv)."
        if not shutil.which("pw-record"):
            return False, "Streaming voice input needs pw-record (PipeWire)."
        rate = int(self._vosk_rate or 16000)
        try:
            from vosk import KaldiRecognizer
        except Exception:
            return False, "Vosk is not installed in this Python environment."
        rec = KaldiRecognizer(model, rate)
        rec.SetWords(False)

        cmd = ["pw-record", "-a", "--rate", str(rate), "--channels", "1", "--format", "s16"]
        if device:
            cmd += ["--target", device]
        cmd += ["-"]

        self._cancel_listen.clear()
        try:
            proc = subprocess.Popen(
                cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
        except Exception as e:
            return False, f"Recording failed: {e}"

        bytes_per_sec = rate * 2
        chunk_size = max(320, int(bytes_per_sec * 0.1))

        text_parts: list[str] = []
        partial = ""
        last_partial = ""
        prev_partial = ""
        last_partial_at = 0.0
        speech_started = False
        started_at = time.time()
        silence = 0.0
        rms_window: deque = deque(maxlen=30)
        noise = 40.0
        speech_above = 0.0
        total = 0.0
        reason = "timeout"

        try:
            fd = proc.stdout.fileno()
            while total < max_seconds:
                if self._cancel_listen.is_set():
                    reason = "cancelled"
                    break
                ready, _, _ = select.select([fd], [], [], 0.1)
                if not ready:
                    if not speech_started and (time.time() - started_at) > wait_speech:
                        reason = "no_speech"
                        break
                    continue
                data = os.read(fd, chunk_size)
                if not data:
                    break
                if len(data) % 2:
                    data = data[:-1]
                dt = len(data) / float(bytes_per_sec)
                total += dt
                rms = _rms(data)

                # Estimate the noise floor as the 10th percentile of the last
                # ~3 seconds. This stays reliable even if the user starts
                # speaking immediately after pressing MIC or the room is noisy.
                rms_window.append(rms)
                if len(rms_window) >= 5:
                    ordered = sorted(rms_window)
                    noise = ordered[max(0, int(len(ordered) * 0.10) - 1)]
                else:
                    noise = min(rms_window)
                noise = max(8.0, noise)

                start_thresh = max(90.0, noise * 1.8 + 40.0)
                stop_thresh = max(70.0, noise * 1.35 + 20.0)
                speaking_now = rms > (stop_thresh if speech_started else start_thresh)

                # Feed raw audio to Vosk; its acoustic front-end normalizes levels
                # itself, and artificial gain can hurt accuracy.
                endpoint = rec.AcceptWaveform(data)
                got_text = False
                if endpoint:
                    try:
                        res = json.loads(rec.Result())
                        if res.get("text"):
                            text_parts.append(res["text"])
                            got_text = True
                    except Exception:
                        pass
                try:
                    p = json.loads(rec.PartialResult()).get("partial", "").strip()
                except Exception:
                    p = ""

                if got_text:
                    # Vosk finalized an utterance with text.
                    speech_started = True
                    silence = 0.0
                    speech_above = 0.0
                elif not speech_started:
                    if speaking_now:
                        speech_above += dt
                    else:
                        speech_above = max(0.0, speech_above - dt * 0.5)
                    if p or speech_above >= 0.12:
                        speech_started = True
                        silence = 0.0
                        speech_above = 0.0
                    elif (time.time() - started_at) > wait_speech:
                        reason = "no_speech"
                        break
                else:
                    if speaking_now or (p and p != prev_partial):
                        silence = 0.0
                    else:
                        silence += dt

                if on_partial is not None and speech_started and p and p != last_partial:
                    if (time.time() - last_partial_at) > 0.15:
                        last_partial = p
                        partial = p
                        last_partial_at = time.time()
                        on_partial(p)

                prev_partial = p

                if speech_started and silence > silence_end:
                    reason = "silence"
                    break
        except Exception as e:
            return False, f"Recording failed: {e}"
        finally:
            try:
                proc.terminate()
            except Exception:
                pass
            try:
                proc.wait(timeout=2)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass

        if reason == "cancelled":
            return False, "Cancelled."
        if not speech_started:
            return False, "I didn't hear anything. Please try again."

        try:
            final = json.loads(rec.FinalResult())
            if final.get("text") and (not text_parts or final["text"] != text_parts[-1]):
                text_parts.append(final["text"])
        except Exception:
            pass

        text_out = " ".join(p for p in text_parts if p).strip() or partial
        if not text_out:
            return False, "I couldn't understand what you said. Please try again."
        return True, text_out

    # ---------------- speech synthesis ----------------

    def stop_speaking(self):
        with self._speech_lock:
            procs = list(self._speech_procs)
            self._speech_procs.clear()
        for p in procs:
            try:
                p.terminate()
            except Exception:
                pass

    def _tts_clean(self, text: str) -> str:
        t = re.sub(r"https?://\S+", "link", text or "")
        t = re.sub(r"[*_`#]+", "", t)
        t = re.sub(r"\s+", " ", t).strip()
        return t[:900]

    def speak(self, text: str, on_done=None):
        """Speak via espeak-ng piped to paplay/pw-play (PipeWire/Pulse friendly)."""
        def _run():
            try:
                self.stop_speaking()
                clean = self._tts_clean(text)
                if not clean:
                    return
                rate = str(self.settings.get("tts_rate", 165))
                voice = self.settings.get("tts_voice", "en-us")
                player_cmd = None
                if shutil.which("paplay"):
                    player_cmd = ["paplay"]
                elif shutil.which("pw-play"):
                    player_cmd = ["pw-play", "-"]

                if player_cmd is None:
                    p = subprocess.Popen(
                        ["espeak-ng", "-s", rate, "-v", voice, clean],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    )
                    with self._speech_lock:
                        self._speech_procs.append(p)
                    p.wait(timeout=180)
                    return

                p1 = subprocess.Popen(
                    ["espeak-ng", "-s", rate, "-v", voice, "--stdout", clean],
                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                )
                p2 = subprocess.Popen(
                    player_cmd, stdin=p1.stdout,
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                )
                try:
                    p1.stdout.close()
                except Exception:
                    pass
                with self._speech_lock:
                    self._speech_procs.extend([p1, p2])
                try:
                    p2.wait(timeout=180)
                except Exception:
                    try:
                        p2.terminate()
                    except Exception:
                        pass
                try:
                    p1.wait(timeout=5)
                except Exception:
                    try:
                        p1.terminate()
                    except Exception:
                        pass
            except Exception:
                pass
            finally:
                with self._speech_lock:
                    self._speech_procs = [p for p in self._speech_procs if p.poll() is None]
                if on_done:
                    try:
                        on_done()
                    except Exception:
                        pass

        threading.Thread(target=_run, daemon=True).start()

    # ---------------- text correction ----------------

    def _clean(self, text: str) -> str:
        return re.sub(r"\s+", " ", text.strip().lower())

    def correct_text(self, text: str) -> str:
        """Lightweight auto word correction for common typos/mishears and filler phrases."""
        if not text or not text.strip():
            return text
        import difflib

        raw = text.strip()
        s = " " + raw.lower() + " "
        phrase_fixes = [
            (" hey jarvis ", " "), (" ok jarvis ", " "), (" hello jarvis ", " hello "),
            (" you tube music ", " youtube music "), (" you tube ", " youtube "),
            (" u tube ", " youtube "), (" youtubemusic ", " youtube music "),
            (" you toob ", " youtube "), (" yutube ", " youtube "),
            (" inter net ", " internet "), (" fire fox ", " firefox "),
            (" what's ", " what is "), (" whats ", " what is "),
            (" who's ", " who is "), (" how's ", " how is "),
            (" capitol of ", " capital of "), (" capital off ", " capital of "),
            (" capitol ", " capital "),
            (" could you please ", " "), (" can you please ", " "),
            (" would you please ", " "), (" could you ", " "),
            (" can you ", " "), (" can u ", " "), (" would you ", " "),
            (" i want you to ", " "), (" i need you to ", " "),
            (" i want to ", " "), (" i would like to ", " "), (" i wanna ", " "),
            (" go ahead and ", " "), (" kindly ", " "),
            (" please ", " "), (" pls ", " "), (" plz ", " "),
            (" tell me the ", " what is the "),
            (" shut down ", " shutdown "), (" power off ", " shutdown "),
            (" log out ", " logout "), (" sign out ", " logout "),
            (" what is going on ", " what is happening "),
        ]
        for a, b in phrase_fixes:
            s = s.replace(a, b)
        s = re.sub(r"\s+", " ", s).strip()

        corrections = {
            "opne": "open", "opean": "open", "oen": "open", "opn": "open", "opem": "open",
            "launhc": "launch", "lauch": "launch", "stat": "start",
            "plya": "play", "plai": "play", "palay": "play", "paly": "play", "plau": "play",
            "musci": "music", "muisc": "music", "msuic": "music", "musik": "music",
            "viedo": "video", "vidoe": "video", "vido": "video",
            "yotube": "youtube", "youtub": "youtube", "youtue": "youtube",
            "yutub": "youtube", "utube": "youtube", "yuotube": "youtube", "youtbe": "youtube",
            "serach": "search", "seach": "search", "saerch": "search",
            "googl": "google", "gogle": "google",
            "caluclate": "calculate", "calculte": "calculate", "calcualte": "calculate",
            "wat": "what", "waht": "what", "wht": "what",
            "tiem": "time", "tme": "time", "dat": "date", "dte": "date",
            "hlep": "help", "hepl": "help",
            "volum": "volume", "vloume": "volume", "voulme": "volume", "volumn": "volume",
            "brower": "browser", "brwoser": "browser",
            "firefix": "firefox", "firefos": "firefox", "firfox": "firefox", "firefox": "firefox",
            "teminal": "terminal", "terminl": "terminal",
            "fils": "files", "flie": "file",
            "clos": "close", "clsoe": "close",
            "thnak": "thank", "tahnk": "thank",
            "capitol": "capital", "captial": "capital", "capita": "capital",
            "indai": "india", "inida": "india", "frnace": "france",
            "wether": "weather", "wheather": "weather", "weahter": "weather",
            "temprature": "temperature", "tempreature": "temperature",
            "batery": "battery", "battrey": "battery", "baterry": "battery", "battry": "battery",
            "timmer": "timer", "tmer": "timer",
            "screenshoot": "screenshot", "screnshot": "screenshot", "screensot": "screenshot",
            "wikipidia": "wikipedia", "wikipeida": "wikipedia", "wikipedia": "wikipedia",
            "rebot": "reboot", "restat": "restart", "suspened": "suspend", "suspnd": "suspend",
            "screeen": "screen", "skreen": "screen",
            "wheather": "weather",
            # Indian-accent / Vosk mishear fixes
            "jervis": "jarvis", "jarves": "jarvis", "javis": "jarvis", "jarwis": "jarvis",
            "jaris": "jarvis", "jarbis": "jarvis", "jardis": "jarvis", "jarvi": "jarvis",
            "vot": "what", "vat": "what", "vhat": "what", "wot": "what", "whast": "what",
            "wolume": "volume", "valum": "volume", "wolume": "volume",
            "youtoob": "youtube", "youtoube": "youtube", "yutyoob": "youtube",
            "youthube": "youtube", "youtubee": "youtube",
            "musics": "music", "musick": "music", "museek": "music",
            "pleez": "please", "plise": "please", "pliss": "please",
            "opning": "opening", "opneing": "opening",
            "fire fox": "firefox", "fare fox": "firefox",
            "wether": "weather", "weathar": "weather",
            "capitel": "capital", "kaptal": "capital",
            "battary": "battery", "bettary": "battery",
            "screnshoot": "screenshot",
        }
        known = [
            "open", "launch", "start", "run", "play", "music", "video", "youtube",
            "search", "google", "lookup", "look", "up", "calculate", "compute", "solve",
            "what", "time", "date", "day", "year", "help", "hello", "hi", "hey",
            "good", "morning", "afternoon", "evening", "night", "who", "how", "where",
            "when", "why", "tell", "joke", "thanks", "thank", "you", "exit", "quit",
            "close", "browser", "firefox", "files", "file", "terminal", "settings",
            "on", "is", "the", "for", "me", "my", "name", "today", "about", "system",
            "info", "information", "status", "jarvis", "capital", "of", "off", "india",
            "france", "usa", "united", "states", "weather", "temperature", "forecast",
            "in", "volume", "mute", "unmute", "louder", "quieter", "increase", "decrease",
            "turn", "raise", "lower", "set", "sound", "timer", "minute", "minutes",
            "second", "seconds", "hour", "hours", "cancel", "battery", "charging",
            "memory", "ram", "cpu", "usage", "uptime", "screenshot", "take", "screen",
            "wikipedia", "wiki", "define", "meaning", "explain", "remember", "forget",
            "shutdown", "reboot", "restart", "suspend", "sleep", "lock", "power",
            "yes", "no", "confirm", "playing", "song", "track", "next", "previous",
            "pause", "resume", "playback", "media", "current", "volume", "percent",
            "temperature", "hot", "cold", "make", "change", "repeat", "say", "again",
            "did", "more", "details", "elaborate", "jokes", "made", "created", "built",
            "call", "remember", "forget", "clear", "reset", "conversation", "console",
            "world", "earth", "sun", "moon", "space", "computer", "linux", "python",
            "arch", "ai", "start", "stop", "quiet", "silence", "talking", "speaking",
            "times", "plus", "minus", "multiplied", "divided", "multiply", "square",
            "root", "power", "raised", "over", "value", "equals", "equal", "answer",
            "french", "german", "japanese", "capital", "city", "cities", "country",
            "countries", "state", "president", "prime", "minister", "planet", "largest",
            "smallest", "longest", "highest", "fastest", "language", "programming",
            "your", "yours", "are", "was", "were", "am", "be", "been", "being", "do",
            "does", "did", "done", "have", "has", "had", "will", "can", "could",
            "should", "would", "may", "might", "must", "shall", "it", "its", "this",
            "that", "these", "those", "there", "their", "they", "them", "we", "us",
            "our", "he", "she", "him", "her", "his", "not", "and", "or", "but", "with",
            "from", "by", "at", "as", "if", "then", "than", "so", "such", "some", "any",
            "all", "just", "now", "also", "very", "much", "many", "most", "well",
            "better", "best", "like", "want", "need", "know", "love", "live", "life",
            "people", "person", "old", "new", "young", "big", "small", "large", "long",
            "short", "high", "low", "fast", "slow", "first", "last", "one", "two",
            "three", "four", "five", "six", "seven", "eight", "nine", "ten", "hundred",
            "thousand", "million", "billion", "age", "purpose", "meaning", "explain",
            "different", "between", "because", "before", "after", "during", "while",
            "through", "under", "again", "never", "always", "often", "sometimes", "here",
            "home", "work", "school", "book", "movie", "film", "game", "food", "water",
            "fire", "air", "light", "dark", "red", "blue", "green", "white", "black",
            "human", "animal", "dog", "cat", "bird", "tree", "flower", "mountain", "river",
            "ocean", "sea", "sky", "star", "planet", "mars", "jupiter", "saturn", "venus",
            "mercury", "neptune", "uranus", "pluto", "galaxy", "universe", "gravity",
            "energy", "atom", "molecule", "cell", "dna", "brain", "heart", "body",
            "history", "science", "math", "mathematics", "physics", "chemistry", "biology",
            "technology", "internet", "software", "hardware", "computer", "phone",
            "india", "france", "japan", "china", "russia", "america", "europe", "asia",
            "africa", "australia", "canada", "germany", "italy", "spain", "brazil",
            "delhi", "mumbai", "london", "paris", "tokyo", "new", "york", "washington",
            "moon", "nasa", "spacex", "tesla", "google", "microsoft", "apple", "amazon",
            "world", "war", "peace", "music", "song", "movie", "sport", "cricket",
            "football", "tennis", "chess", "art", "paint", "color", "number", "letter",
            "word", "sentence", "question", "problem", "solution", "idea", "dream",
            "happy", "sad", "angry", "tired", "hungry", "sleepy", "bored", "excited",
            "feeling", "feel", "think", "thought", "mind", "soul", "god", "religion",
            "money", "price", "cost", "value", "market", "bank", "city", "village",
            "road", "car", "train", "plane", "ship", "travel", "holiday", "birthday",
            "morning", "evening", "night", "afternoon", "today", "tomorrow", "yesterday",
            "week", "month", "year", "monday", "tuesday", "wednesday", "thursday",
            "friday", "saturday", "sunday", "january", "february", "march", "april",
            "may", "june", "july", "august", "september", "october", "november", "december",
            "hour", "minute", "second", "half", "quarter", "double", "triple",
            "indian", "american", "british", "japanese", "chinese", "russian", "german",
            "italian", "spanish", "australian", "canadian", "african", "european", "asian",
            "timers", "reminders", "reminder", "cancel", "app", "apps", "application",
            "applications", "things", "stuff", "anything", "something", "nothing",
            "everything", "someone", "anyone", "everyone", "else", "other", "another",
            "india's", "world's", "latest", "current", "news", "today's", "tomorrow's",
        ]

        fixed = []
        for w in s.split():
            lw = w.lower().strip(".,!?")
            if lw in corrections:
                fixed.append(corrections[lw])
                continue
            if re.fullmatch(r"[0-9\.\+\-\*\/\%\(\)\^\=]+", lw):
                fixed.append(w)
                continue
            if lw in known or len(lw) <= 3 or (lw.endswith("s") and lw[:-1] in known):
                fixed.append(w)
                continue
            cutoff = 0.92 if len(lw) == 4 else 0.86
            match = difflib.get_close_matches(lw, known, n=1, cutoff=cutoff)
            fixed.append(match[0] if match else w)

        result = " ".join(fixed).strip()
        # Strip a leading wake word/name when followed by an actual command
        result = re.sub(r"^(?:(?:hey|ok|okay|hello|hi)\s+)?jarvis[\s,!.:]+", "", result).strip()
        # Vosk sometimes hears "Jarvis, ..." as "if i, ..." at the start
        result = re.sub(
            r"^(?:if i|if|i)\s+(?=(?:open|launch|start|run|play|search|google|set|turn|take|"
            r"show|tell|what|who|where|when|why|how|weather|volume|mute|unmute|call|remember|"
            r"clear|reset|cancel|repeat|goodbye|exit|quit)\b)",
            "", result,
        ).strip()
        # second pass phrase cleanup
        s2 = " " + result.lower() + " "
        for a, b in [
            (" capital off ", " capital of "),
            (" you tube music ", " youtube music "),
            (" you tube ", " youtube "),
            (" please ", " "),
            (" pls ", " "), (" plz ", " "),
        ]:
            s2 = s2.replace(a, b)
        result = re.sub(r"\s+", " ", s2).strip()
        return result if result else raw

    # ---------------- app launcher ----------------

    def _load_desktop_entries(self):
        if self._desktop_entries is not None:
            return self._desktop_entries
        entries = []
        dirs = [
            os.path.expanduser("~/.local/share/applications"),
            "/usr/share/applications",
            "/usr/local/share/applications",
        ]
        for d in dirs:
            if not os.path.isdir(d):
                continue
            try:
                names = os.listdir(d)
            except Exception:
                continue
            for fn in names:
                if not fn.endswith(".desktop"):
                    continue
                try:
                    with open(os.path.join(d, fn), encoding="utf-8", errors="ignore") as f:
                        content = f.read()
                except Exception:
                    continue
                if re.search(r"^(?:NoDisplay|Hidden)=true", content, re.M):
                    continue
                sect = re.search(r"\[Desktop Entry\](.*?)(?:\n\[|\Z)", content, re.S)
                if not sect:
                    continue
                body = sect.group(1)

                def get(key):
                    m = re.search(rf"^{re.escape(key)}=(.*)$", body, re.M)
                    return m.group(1).strip() if m else ""

                typ = get("Type")
                exec_ = get("Exec")
                if typ != "Application" or not exec_:
                    continue
                entries.append({
                    "id": fn[:-8],
                    "name": get("Name"),
                    "generic": get("GenericName"),
                    "comment": get("Comment"),
                    "keywords": [k.strip().lower() for k in get("Keywords").split(";") if k.strip()],
                    "exec": exec_,
                })
        self._desktop_entries = entries
        return entries

    def _match_entry(self, query: str, entries=None, exact_id_only: bool = False):
        entries = entries if entries is not None else self._load_desktop_entries()
        q = query.lower().strip()
        best = None
        best_score = 0
        for e in entries:
            name = (e["name"] or "").lower()
            eid = e["id"].lower()
            generic = (e["generic"] or "").lower()
            score = 0
            if q == eid or q == name or q == f"{eid}.desktop":
                score = 100
            elif exact_id_only:
                score = 0
            elif name.startswith(q) or eid.startswith(q):
                score = 80
            elif q in name or name in q:
                score = 65
            elif q in e["keywords"]:
                score = 60
            elif generic and (q == generic or q in generic):
                score = 50
            elif any(q in k for k in e["keywords"]):
                score = 40
            if score > best_score:
                best_score = score
                best = e
        return best if best_score >= 40 else None

    def _launch_desktop(self, entry) -> tuple[bool, str]:
        exec_line = re.sub(r"\s*%[a-zA-Z]", "", entry.get("exec", ""))
        try:
            parts = shlex.split(exec_line)
        except Exception:
            return False, f"Invalid launch command for {entry.get('name', 'app')}."
        if not parts:
            return False, f"Could not launch {entry.get('name', 'app')}."
        try:
            proc = subprocess.Popen(
                parts, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                start_new_session=True, cwd=os.path.expanduser("~"),
            )
        except FileNotFoundError:
            return False, f"I couldn't find the executable for {entry.get('name', 'app')}."
        except Exception as e:
            return False, f"I couldn't open {entry.get('name', 'app')}: {e}"
        time.sleep(0.25)
        if proc.poll() is not None and proc.returncode not in (0, None):
            return False, f"{entry.get('name', 'app')} exited immediately (it may need a terminal)."
        return True, f"Opening {entry.get('name') or entry.get('id')}."

    def _open_app(self, app_name: str) -> tuple[bool, str]:
        name = app_name.strip().strip("\"'")
        if not name:
            return False, "Please tell me which app to open."
        low = name.lower()
        alias_candidates = {
            "browser": ["firefox"],
            "web browser": ["firefox"],
            "file manager": ["org.kde.dolphin", "pcmanfm-qt", "pcmanfm"],
            "files": ["org.kde.dolphin", "pcmanfm-qt", "pcmanfm"],
            "terminal": ["kitty", "qterminal", "org.kde.konsole"],
            "text editor": ["code-oss", "l3afpad", "vim"],
            "editor": ["code-oss", "l3afpad"],
            "music player": ["vlc"],
            "video player": ["vlc"],
            "code": ["code-oss"],
            "vscode": ["code-oss"],
            "vs code": ["code-oss"],
        }
        entries = self._load_desktop_entries()
        entry = None
        if low in alias_candidates:
            for cand in alias_candidates[low]:
                entry = self._match_entry(cand, entries, exact_id_only=True)
                if entry:
                    break
        if entry is None:
            entry = self._match_entry(low, entries)
        if entry is not None:
            return self._launch_desktop(entry)

        exe = shutil.which(name)
        if exe:
            try:
                proc = subprocess.Popen(
                    [exe], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    start_new_session=True,
                )
                time.sleep(0.25)
                if proc.poll() is not None and proc.returncode not in (0, None):
                    return False, f"'{name}' exited immediately. It may need a terminal."
                return True, f"Opening {name}."
            except Exception as e:
                return False, f"I couldn't open '{name}': {e}"

        path = os.path.expanduser(name)
        if os.path.exists(path):
            try:
                subprocess.Popen(
                    ["xdg-open", path], stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL, start_new_session=True,
                )
                return True, f"Opening {name}."
            except Exception as e:
                return False, f"I couldn't open '{name}': {e}"

        return False, (
            f"I couldn't find an app named '{name}'. Try 'open firefox', "
            "'open terminal', or 'open files'."
        )

    # ---------------- media ----------------

    def _play_youtube_music(self, query: str) -> str:
        q = query.strip()
        if not q or q.lower() in {"music", "songs", "song"}:
            webbrowser.open("https://music.youtube.com/")
            return "Opening YouTube Music."
        url = f"https://music.youtube.com/search?q={quote_plus(q)}"
        webbrowser.open(url)
        return f"Playing '{q}' on YouTube Music."

    def _resolve_youtube_video(self, query: str) -> str | None:
        try:
            html = _http_get(
                f"https://www.youtube.com/results?search_query={quote_plus(query)}",
                timeout=6,
                headers={"User-Agent": "Mozilla/5.0"},
            )
            match = re.search(r'"videoId":"([a-zA-Z0-9_-]{11})"', html)
            if match:
                return f"https://www.youtube.com/watch?v={match.group(1)}"
        except Exception:
            return None
        return None

    def _play_youtube_video(self, query: str) -> str:
        q = query.strip()
        if not q:
            webbrowser.open("https://www.youtube.com/")
            return "Opening YouTube."
        url = self._resolve_youtube_video(q)
        if url:
            webbrowser.open(url)
            return f"Playing '{q}' on YouTube."
        webbrowser.open(f"https://www.youtube.com/results?search_query={quote_plus(q)}")
        return f"Showing YouTube results for '{q}'."

    # ---------------- knowledge / answers ----------------

    def _answer_capital(self, subject: str) -> str:
        s = subject.lower().strip(" ?.")
        s = re.sub(r"^(?:the\s+)?capital\s+of\s+", "", s)
        s = re.sub(r"^(?:the\s+)", "", s)
        aliases = {
            "us": "usa", "u s a": "usa", "u.s.a": "usa", "u.s.a.": "usa",
            "america": "usa", "united states of america": "usa",
            "uk": "uk", "u k": "uk", "britain": "uk", "great britain": "uk",
            "uae": "uae", "united arab emirates": "uae",
        }
        s = aliases.get(s, s)
        capitals = {
            "india": "New Delhi", "france": "Paris", "usa": "Washington, D.C.",
            "united states": "Washington, D.C.", "uk": "London", "united kingdom": "London",
            "england": "London", "japan": "Tokyo", "russia": "Moscow", "china": "Beijing",
            "australia": "Canberra", "pakistan": "Islamabad", "nepal": "Kathmandu",
            "germany": "Berlin", "italy": "Rome", "spain": "Madrid", "canada": "Ottawa",
            "brazil": "Brasilia", "bangladesh": "Dhaka", "sri lanka": "Sri Jayawardenepura Kotte",
            "south korea": "Seoul", "north korea": "Pyongyang", "indonesia": "Jakarta",
            "thailand": "Bangkok", "malaysia": "Kuala Lumpur", "singapore": "Singapore",
            "iran": "Tehran", "iraq": "Baghdad", "egypt": "Cairo", "kenya": "Nairobi",
            "south africa": "Pretoria", "nigeria": "Abuja", "mexico": "Mexico City",
            "argentina": "Buenos Aires", "turkey": "Ankara", "greece": "Athens",
            "portugal": "Lisbon", "netherlands": "Amsterdam", "switzerland": "Bern",
            "sweden": "Stockholm", "norway": "Oslo", "denmark": "Copenhagen",
            "poland": "Warsaw", "ukraine": "Kyiv", "ireland": "Dublin",
            "scotland": "Edinburgh", "wales": "Cardiff", "new zealand": "Wellington",
            "uae": "Abu Dhabi", "saudi arabia": "Riyadh", "israel": "Jerusalem",
            "philippines": "Manila", "vietnam": "Hanoi", "bhutan": "Thimphu",
            "maldives": "Male", "afghanistan": "Kabul", "myanmar": "Naypyidaw",
        }
        self.context["last_topic"] = "capital"
        self.context["last_subject"] = f"capital of {s}"
        if s in capitals:
            return f"The capital of {s.title()} is {capitals[s]}."
        webbrowser.open(f"https://www.google.com/search?q={quote_plus('capital of ' + subject)}")
        return f"I opened a web search for the capital of {subject}."

    def _wiki_summary(self, query: str):
        base = "https://en.wikipedia.org/api/rest_v1/page/summary/"
        data = _http_json(base + quote_plus(query.replace(" ", "_")), timeout=5)
        if data and data.get("extract") and data.get("type") not in ("disambiguation",):
            return data.get("title", query), _trim_sentences(data["extract"])
        s = _http_json(
            "https://en.wikipedia.org/w/api.php?action=query&list=search&srsearch="
            + quote_plus(query) + "&format=json&srlimit=1", timeout=5,
        )
        try:
            title = s["query"]["search"][0]["title"]
        except Exception:
            return None, None
        data = _http_json(base + quote_plus(title.replace(" ", "_")), timeout=5)
        if data and data.get("extract") and data.get("type") not in ("disambiguation",):
            return data.get("title", title), _trim_sentences(data["extract"])
        return None, None

    def _ddg_answer(self, query: str):
        data = _http_json(
            "https://api.duckduckgo.com/?q=" + quote_plus(query)
            + "&format=json&no_html=1&skip_disambig=1", timeout=5,
        )
        if not data:
            return None
        for key in ("Answer", "AbstractText", "Definition"):
            v = (data.get(key) or "").strip()
            if v:
                return _trim_sentences(v) if len(v) > 340 else v
        return None

    def _answer_info(self, topic: str) -> str:
        q = topic.strip(" ?!.")
        if not q:
            return "Tell me what you want to know about."
        key = re.sub(r"^(?:the|a|an)\s+", "", q.lower())
        key = re.sub(r"\s+", " ", key)
        if key in LOCAL_FACTS:
            self.context["last_topic"] = "info"
            self.context["last_subject"] = key
            return LOCAL_FACTS[key]
        title, extract = self._wiki_summary(q)
        if extract:
            self.context["last_topic"] = "info"
            self.context["last_subject"] = title or q
            return extract
        ddg = self._ddg_answer(q)
        if ddg:
            self.context["last_topic"] = "info"
            self.context["last_subject"] = q
            return ddg
        self.context["last_topic"] = "info"
        self.context["last_subject"] = q
        webbrowser.open(f"https://www.google.com/search?q={quote_plus(q)}")
        return f"I don't have an instant answer for that, so I opened a web search for '{q}'."

    def _answer_weather(self, location: str) -> str:
        loc = (location or "").strip(" ?.")
        loc = re.sub(r"^(?:in|at|for)\s+", "", loc, flags=re.IGNORECASE).strip()
        url = "https://wttr.in/" + (quote_plus(loc) if loc else "") + "?format=%C,+%t+(feels+like+%f),+humidity+%h,+wind+%w"
        txt = _http_text(url, timeout=8).strip()
        low = txt.lower()
        bad = (not txt) or ("<html" in low) or ("unknown location" in low) or ("sorry" in low) or ("not found" in low)
        if bad:
            webbrowser.open("https://wttr.in/" + quote_plus(loc))
            return f"I couldn't fetch the weather for {loc or 'your location'}, so I opened wttr.in."
        txt = re.sub(r"\s+", " ", txt)
        self.context["last_topic"] = "weather"
        self.context["last_subject"] = loc or "my location"
        if loc:
            return f"Weather in {loc.title()}: {txt}."
        return f"Current weather: {txt}."

    # ---------------- math ----------------

    def _try_math(self, text: str):
        s = text.lower().strip(" ?!.")
        s = _words_to_numbers(s)
        s = re.sub(r"\bplus\b", "+", s)
        s = re.sub(r"\bminus\b", "-", s)
        s = re.sub(r"\b(?:times|multiplied by|multiply by)\b", "*", s)
        s = re.sub(r"\bdivided by\b", "/", s)
        s = re.sub(r"\b(?:to the power of|raised to the power of|power)\b", "^", s)
        sq = re.search(r"square root of\s+([0-9\.]+)", s)
        if sq:
            try:
                val = math.sqrt(float(sq.group(1)))
                if float(val).is_integer():
                    val = int(val)
                return f"The answer is {val}."
            except Exception:
                return None
        s = re.sub(
            r"\b(?:what is|what's|whats|calculate|compute|solve|evaluate|how much is|whats the value of|what is the value of)\b",
            " ", s,
        )
        s = s.strip(" ?!.")
        s = re.sub(r"\s+", " ", s)
        if not s or len(s) > 80:
            return None
        if not re.fullmatch(r"[0-9\.\+\-\*\/\%\(\)\s\^]+", s):
            return None
        if not re.search(r"\d", s) or not re.search(r"[\+\-\*\/\%\^]", s):
            return None
        if s.count("^") > 1:
            return None
        for m in re.finditer(r"(\d+(?:\.\d+)?)\s*\^\s*(\d+(?:\.\d+)?)", s):
            if float(m.group(1)) > 1e6 or float(m.group(2)) > 100:
                return None
        # avoid giant literals
        for num in re.findall(r"\d+", s):
            if len(num) > 12:
                return None
        expr = s.replace("^", "**")
        try:
            val = eval(expr, {"__builtins__": {}}, {})  # noqa: S307 - restricted charset above
            if isinstance(val, bool) or not isinstance(val, (int, float)):
                return None
            if isinstance(val, float):
                if math.isnan(val) or math.isinf(val):
                    return None
                if val.is_integer():
                    val = int(val)
                else:
                    val = round(val, 6)
            return f"The answer is {val}."
        except Exception:
            return None

    # ---------------- system control helpers ----------------

    def _volume_get(self):
        rc, out, _ = _run_cmd(["wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@"], timeout=3)
        if rc == 0:
            m = re.search(r"Volume:\s*([0-9.]+)", out)
            if m:
                return float(m.group(1)), ("MUTED" in out.upper())
        rc, out, _ = _run_cmd(["pactl", "get-sink-volume", "@DEFAULT_SINK@"], timeout=3)
        m = re.search(r"(\d+)%", out)
        if rc == 0 and m:
            return int(m.group(1)) / 100.0, False
        return None, False

    def _volume_set(self, value: float) -> bool:
        value = max(0.0, min(1.0, value))
        if shutil.which("wpctl"):
            rc, _, _ = _run_cmd(["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", f"{value:.2f}"], timeout=3)
            return rc == 0
        if shutil.which("pactl"):
            rc, _, _ = _run_cmd(
                ["pactl", "set-sink-volume", "@DEFAULT_SINK@", f"{int(round(value * 100))}%"], timeout=3,
            )
            return rc == 0
        return False

    def _volume_mute(self, mute: bool) -> bool:
        val = "1" if mute else "0"
        if shutil.which("wpctl"):
            rc, _, _ = _run_cmd(["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", val], timeout=3)
            return rc == 0
        if shutil.which("pactl"):
            rc, _, _ = _run_cmd(["pactl", "set-sink-mute", "@DEFAULT_SINK@", val], timeout=3)
            return rc == 0
        return False

    def _volume_command(self, t: str):
        t = _words_to_numbers(t)
        m = re.search(r"(?:set|change|make)?\s*(?:the\s+)?volume(?:\s+to)?\s*(\d{1,3})\s*%?$", t)
        if not m:
            m = re.search(r"^(?:set\s+)?volume\s+(\d{1,3})\s*%?$", t)
        if m:
            val = max(0, min(100, int(m.group(1))))
            if self._volume_set(val / 100.0):
                self._volume_mute(False)
                return f"Volume set to {val} percent."
            return "I couldn't change the volume."
        if re.search(r"\b(unmute|turn (?:the )?sound back on|enable (?:the )?sound)\b", t):
            return "Sound unmuted." if self._volume_mute(False) else "I couldn't unmute the sound."
        if re.search(r"\b(mute (?:the )?(?:sound|audio|volume)?|turn off (?:the )?sound)\b", t) or t == "mute":
            if re.search(r"\bunmute\b", t):
                return "Sound unmuted." if self._volume_mute(False) else "I couldn't unmute the sound."
            return "Sound muted." if self._volume_mute(True) else "I couldn't mute the sound."
        m_up = re.search(
            r"\b(?:volume up|increase (?:the )?volume|turn (?:the )?volume up|turn up (?:the )?volume|"
            r"raise (?:the )?volume|louder|volume \+)(?:\s+by)?(?:\s+(\d{1,3}))?", t,
        )
        m_dn = re.search(
            r"\b(?:volume down|decrease (?:the )?volume|turn (?:the )?volume down|turn down (?:the )?volume|"
            r"lower (?:the )?volume|quieter|volume -)(?:\s+by)?(?:\s+(\d{1,3}))?", t,
        )
        if m_up or m_dn:
            cur, _ = self._volume_get()
            if cur is None:
                return "I couldn't read the current volume."
            delta = int((m_up or m_dn).group(1) or 5)
            new = cur + delta / 100.0 if m_up else cur - delta / 100.0
            new = max(0.0, min(1.0, new))
            if self._volume_set(new):
                return f"Volume {round(new * 100)} percent."
            return "I couldn't change the volume."
        if re.search(r"\b(volume|sound)\b", t):
            cur, muted = self._volume_get()
            if cur is None:
                return "I couldn't read the volume level."
            suffix = " and muted" if muted else ""
            return f"Volume is {round(cur * 100)} percent{suffix}."
        return None

    def _proc_rss_mb(self):
        try:
            with open("/proc/self/statm") as f:
                pages = int(f.read().split()[1])
            return int(pages * os.sysconf("SC_PAGE_SIZE") / (1024 * 1024))
        except Exception:
            return 0

    def _mem_info(self):
        try:
            info = {}
            with open("/proc/meminfo") as f:
                for line in f:
                    if ":" in line:
                        k, v = line.split(":", 1)
                        info[k.strip()] = int(v.strip().split()[0])
            total = info.get("MemTotal", 0) / (1024 * 1024)
            avail = info.get("MemAvailable", info.get("MemFree", 0)) / (1024 * 1024)
            return total, max(0.0, total - avail)
        except Exception:
            return 0.0, 0.0

    def _battery(self):
        for d in glob.glob("/sys/class/power_supply/BAT*") + glob.glob("/sys/class/power_supply/battery*"):
            try:
                with open(os.path.join(d, "capacity")) as f:
                    cap = int(f.read().strip())
                try:
                    with open(os.path.join(d, "status")) as f:
                        status = f.read().strip()
                except Exception:
                    status = ""
                return cap, status
            except Exception:
                continue
        return None, None

    def _system_status(self, kind: str) -> str:
        rss = self._proc_rss_mb()
        if kind == "battery":
            cap, status = self._battery()
            if cap is None:
                return "I couldn't find a battery on this system."
            extra = f" ({status.lower()})" if status else ""
            return f"Battery is {cap} percent{extra}."
        if kind == "memory":
            total, used = self._mem_info()
            if total <= 0:
                return "I couldn't read memory usage."
            return (
                f"RAM: {used:.1f} of {total:.1f} GB used "
                f"({round(used / total * 100)} percent). Jarvis is using about {rss} MB."
            )
        if kind == "cpu":
            try:
                l1, l5, l15 = os.getloadavg()
            except Exception:
                return "I couldn't read the CPU load."
            return (
                f"CPU load average is {l1:.2f}, {l5:.2f}, {l15:.2f} across "
                f"{os.cpu_count()} cores. Jarvis is using about {rss} MB of RAM."
            )
        if kind == "uptime":
            try:
                with open("/proc/uptime") as f:
                    secs = float(f.read().split()[0])
                return f"System uptime is {_fmt_duration(secs)}. Jarvis is using about {rss} MB of RAM."
            except Exception:
                return "I couldn't read the system uptime."
        # all
        parts = []
        total, used = self._mem_info()
        if total > 0:
            parts.append(f"RAM {used:.1f} of {total:.1f} GB used ({round(used / total * 100)} percent)")
        try:
            l1, l5, l15 = os.getloadavg()
            parts.append(f"load average {l1:.2f}, {l5:.2f}, {l15:.2f} across {os.cpu_count()} cores")
        except Exception:
            pass
        cap, status = self._battery()
        if cap is not None:
            parts.append(f"battery {cap} percent{(' ' + status.lower()) if status else ''}")
        try:
            with open("/proc/uptime") as f:
                secs = float(f.read().split()[0])
            parts.append(f"uptime {_fmt_duration(secs)}")
        except Exception:
            pass
        if rss:
            parts.append(f"Jarvis itself is using about {rss} MB of RAM")
        if not parts:
            return "I couldn't read the system status."
        return "System status: " + "; ".join(parts) + "."

    def _screenshot(self) -> str:
        out_dir = os.path.expanduser("~/Pictures/Screenshots")
        try:
            os.makedirs(out_dir, exist_ok=True)
        except Exception:
            out_dir = "/tmp/opencode"
        path = os.path.join(out_dir, datetime.now().strftime("jarvis-%Y%m%d-%H%M%S.png"))
        if shutil.which("grim"):
            rc, _, err = _run_cmd(["grim", path], timeout=8)
            if rc == 0 and os.path.exists(path):
                try:
                    subprocess.Popen(
                        ["notify-send", "-i", path, "Jarvis", f"Screenshot saved: {path}"],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                        start_new_session=True,
                    )
                except Exception:
                    pass
                return f"Screenshot saved to {path}."
            return f"I couldn't take a screenshot with grim. {err or ''}".strip()
        return "I couldn't take a screenshot because grim is not installed."

    def _set_timer(self, seconds: float, label: str) -> str:
        def fire():
            with self._timers_lock:
                self._timers = [x for x in self._timers if x.is_alive()]
            msg = f"Your timer for {label} is finished."
            try:
                subprocess.Popen(
                    ["notify-send", "-u", "critical", "Jarvis Timer", f"Timer for {label} is up!"],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    start_new_session=True,
                )
            except Exception:
                pass
            self.context["last_reply"] = msg
            self.speak(msg)

        t = threading.Timer(seconds, fire)
        t.daemon = True
        with self._timers_lock:
            self._timers.append(t)
        t.start()
        return f"Timer set for {label}."

    def _cancel_timers(self) -> str:
        with self._timers_lock:
            timers = list(self._timers)
            self._timers = []
        count = 0
        for t in timers:
            try:
                if t.is_alive():
                    t.cancel()
                    count += 1
            except Exception:
                pass
        if count:
            return f"Cancelled {count} timer{'s' if count != 1 else ''}."
        return "There are no active timers."

    def _execute_power(self, action: str) -> str:
        cmds = {
            "shutdown": ["loginctl", "poweroff"],
            "reboot": ["loginctl", "reboot"],
            "suspend": ["loginctl", "suspend"],
            "lock": ["loginctl", "lock-session"],
        }
        cmd = cmds.get(action)
        if not cmd:
            return "Unknown power action."
        rc, out, err = _run_cmd(cmd, timeout=8)
        if rc == 0:
            return {
                "shutdown": "Shutting down now. Goodbye.",
                "reboot": "Rebooting now.",
                "suspend": "Suspending now.",
                "lock": "Locking the screen.",
            }[action]
        return f"I couldn't {action} the system. {err or out or 'Permission denied.'}"

    # ---------------- command handling ----------------

    def handle_command(self, user_text: str) -> str:
        reply = self._handle_command_inner(user_text)
        try:
            self.context["last_user"] = user_text
            self.context["last_reply"] = reply
            hist = self.context.get("history", [])
            hist.append((user_text, reply))
            self.context["history"] = hist[-20:]
        except Exception:
            pass
        return reply

    def _handle_command_inner(self, user_text: str) -> str:
        raw = user_text.strip()
        text = self._clean(raw)
        if not text:
            return "Please say or type a command."
        t = text.strip(" ?!.")

        yes_words = {"yes", "yeah", "yep", "y", "confirm", "do it", "sure", "ok", "okay", "go ahead"}
        no_words = {"no", "nope", "n", "cancel", "don't", "dont", "stop", "abort", "never mind", "nevermind"}

        # ----- pending confirmation (power actions) -----
        pending = self.context.get("pending_action")
        if pending:
            if t in yes_words:
                self.context["pending_action"] = None
                return self._execute_power(pending)
            if t in no_words:
                self.context["pending_action"] = None
                return "Cancelled."
            # any other input cancels the pending action and is processed normally
            self.context["pending_action"] = None

        # ----- exit -----
        if t in {"exit", "quit", "close jarvis", "goodbye", "bye", "bye bye"}:
            return "__EXIT__"

        # ----- stop talking -----
        if t in {"stop", "be quiet", "silence", "stop talking", "shut up", "quiet", "stop speaking", "enough"}:
            self.stop_speaking()
            return "__SILENT__Okay."

        # ----- clear conversation -----
        if t in {"clear", "clear chat", "clear conversation", "reset conversation", "new conversation",
                 "forget everything", "clear console", "clear history", "reset"}:
            self.reset_context()
            return "__CLEAR__Conversation cleared."

        # ----- repeat -----
        if t in {"repeat", "repeat that", "say again", "say that again", "what did you say"}:
            last = self.context.get("last_reply")
            return last if last and not last.startswith("__") else "I don't have anything to repeat yet."

        # ----- chained commands: "open firefox and play lofi on youtube music" -----
        chain = re.split(
            r"\s*(?:,|;)?\s*(?:and then|then|and)\s+(?=(?:open|launch|start|run|play|set|turn|"
            r"take|search|google|mute|unmute|increase|decrease|remind|cancel|lock|show|tell|"
            r"what|who|where|when|why|how|weather|time|date)\b)",
            raw, flags=re.IGNORECASE,
        )
        if len(chain) > 1:
            replies = []
            for piece in chain:
                piece = piece.strip()
                if not piece:
                    continue
                try:
                    sub = self._handle_command_inner(piece)
                except Exception as e:
                    sub = f"An error occurred: {e}"
                if sub:
                    replies.append(sub)
            return " ".join(replies) if replies else "I didn't understand that."

        # ----- name memory -----
        m_name = re.match(r"^(?:my name is|call me)\s+([a-zA-Z][a-zA-Z .'-]{1,30})$", t)
        if m_name:
            name = m_name.group(1).strip().title()
            self.context["user_name"] = name
            return f"Nice to meet you, {name}. I'll remember that."
        if t in {"what is my name", "what's my name", "who am i", "do you know my name"}:
            name = self.context.get("user_name")
            if name:
                return f"Your name is {name}."
            return "I don't know your name yet. Say 'my name is ...' and I'll remember it."

        # ----- conversation follow-ups -----
        last_topic = (self.context.get("last_topic") or "").lower()
        last_subject = (self.context.get("last_subject") or "").strip()

        if t in {"tell me more", "explain", "more", "details", "elaborate", "more info", "more information"}:
            if last_subject:
                if last_topic == "info":
                    webbrowser.open(f"https://en.wikipedia.org/wiki/Special:Search?search={quote_plus(last_subject)}")
                else:
                    webbrowser.open(f"https://www.google.com/search?q={quote_plus(last_subject)}")
                return f"I opened more information about {last_subject}."
            return "Tell me more about what topic?"

        m_follow = re.match(r"^(?:what about|how about|and what about|and|also)\s+(.+)$", t)
        if m_follow and (last_topic or last_subject):
            subject = m_follow.group(1).strip(" ?.!")
            subject = re.sub(r"^(?:the\s+)?capital\s+of\s+", "", subject, flags=re.IGNORECASE).strip()
            if subject:
                if last_topic == "capital":
                    return self._answer_capital(subject)
                if last_topic == "weather":
                    return self._answer_weather(subject)
                if last_topic == "info":
                    return self._answer_info(subject)
                return self._answer_info(subject)

        # ----- greetings / identity / small talk -----
        if re.search(r"\bgood (morning|afternoon|evening|night)\b", t):
            part = re.search(r"\bgood (morning|afternoon|evening|night)\b", t).group(1)
            name = self.context.get("user_name")
            suffix = f", {name}" if name else ""
            if part == "night":
                return f"Good night{suffix}. Sleep well."
            return f"Good {part}{suffix}. How can I help you?"
        if re.search(r"\b(hello|hi|hey|greetings)\b", t) and len(t.split()) <= 5:
            name = self.context.get("user_name")
            return f"Hello, {name}. How can I help you?" if name else "Hello. I am Jarvis, your assistant. How can I help you?"
        if re.search(r"\bwho are you\b|\bwhat is your name\b|\byour name\b|\bintroduce yourself\b", t):
            return "I am Jarvis, a lightweight personal assistant running on your system."
        if re.search(r"\bwho (?:made|created|built|developed) you\b", t):
            return "I was created as your local Jarvis assistant to help with questions and tasks on this system."
        if re.search(r"\bhow are you\b", t):
            name = self.context.get("user_name")
            return f"I am fully operational and ready to help you, {name}." if name else "I am fully operational and ready to assist you."
        if re.search(r"\bthank you\b|\bthanks\b|\bthank u\b", t):
            name = self.context.get("user_name")
            return f"You're welcome, {name}." if name else "You're welcome."
        for k, v in GENERIC_QA.items():
            if k in t:
                return v
        if t in {"what can you do", "help", "commands", "what can i say", "how do i use this"}:
            return HELP_TEXT

        # ----- time / date -----
        if re.search(r"\b(?:what(?:'s| is)? (?:the )?time|time is it|current time|time now|tell me the time)\b", t) or t == "time":
            return f"The current time is {datetime.now().strftime('%I:%M %p')}."
        if re.search(r"\b(?:what(?:'s| is)? (?:the )?(?:date|day)|today'?s date|what day is (?:it|today)|date today)\b", t) or t in {"date", "day today"}:
            return f"Today is {datetime.now().strftime('%A, %B %d, %Y')}."
        if re.search(r"\bwhat year is (?:it|this)\b", t):
            return f"It is {datetime.now().year}."

        # ----- weather -----
        m_w = re.match(
            r"^(?:what is (?:the )?)?(?:weather|temperature|forecast)(?: like)?(?: today)?(?: in (.+))?$", t,
        )
        if not m_w:
            m_w = re.match(r"^how is (?:the )?weather(?: in (.+))?$", t)
        if not m_w:
            m_w = re.match(r"^(?:what is )?the temperature in (.+)$", t)
        if m_w:
            return self._answer_weather(m_w.group(1) or "")

        # ----- math -----
        math_ans = self._try_math(t)
        if math_ans:
            return math_ans

        # ----- music / media controls -----
        if t in {"play music", "play some music", "play songs", "play song"}:
            return self._play_youtube_music("")
        if re.fullmatch(r"(?:pause|resume|play/pause|toggle)\s+(?:the\s+)?(?:music|song|video|media|playback)", t):
            if shutil.which("playerctl"):
                rc, _, _ = _run_cmd(["playerctl", "play-pause"], timeout=3)
                if rc == 0:
                    return "Toggled playback."
            return "I couldn't control the media player right now."
        if t == "next" or re.fullmatch(r"next\s+(?:song|track|video)", t):
            if shutil.which("playerctl"):
                rc, _, _ = _run_cmd(["playerctl", "next"], timeout=3)
                if rc == 0:
                    return "Playing next."
            return "I couldn't skip the track right now."
        if t == "previous" or re.fullmatch(r"(?:previous|last|prev)\s+(?:song|track|video)", t):
            if shutil.which("playerctl"):
                rc, _, _ = _run_cmd(["playerctl", "previous"], timeout=3)
                if rc == 0:
                    return "Playing previous track."
            return "I couldn't go to the previous track right now."
        if t in {"what is playing", "what's playing", "current song", "current track", "now playing", "what song is this"}:
            if shutil.which("playerctl"):
                rc, out, _ = _run_cmd(["playerctl", "metadata", "--format", "{{artist}} - {{title}}"], timeout=3)
                if rc == 0 and out and out.strip(" -"):
                    return f"Now playing: {out}."
                return "Nothing seems to be playing right now."
            return "I couldn't check what's playing."

        # ----- YouTube Music -----
        yt_music_patterns = [
            r"play\s+(.+?)\s+on\s+(?:youtube music|yt music|music youtube)\b",
            r"play\s+(.+?)\s+music\s+on\s+youtube\b",
            r"play\s+music\s+(.+)$",
            r"open\s+youtube music(?:\s+and\s+play\s+(.+))?$",
        ]
        for pat in yt_music_patterns:
            m = re.search(pat, raw, flags=re.IGNORECASE)
            if m:
                query = (m.group(1) or "").strip()
                if query.lower() in {"on youtube music", "on yt music", "music", ""}:
                    query = ""
                return self._play_youtube_music(query)
        if "youtube music" in t and ("play" in t or "open" in t or "listen" in t):
            query = re.sub(r"\b(play|open|on|youtube music|yt music|music|listen to|some|songs?)\b", " ", raw, flags=re.IGNORECASE)
            return self._play_youtube_music(query.strip())

        # ----- YouTube videos -----
        yt_patterns = [
            r"play\s+(.+?)\s+on\s+youtube\b",
            r"play\s+video\s+(?:of\s+|about\s+|called\s+)?(.+)$",
            r"search\s+youtube\s+(?:for\s+)?(.+)$",
            r"youtube\s+(.+)$",
        ]
        for pat in yt_patterns:
            m = re.search(pat, raw, flags=re.IGNORECASE)
            if m:
                return self._play_youtube_video((m.group(1) or "").strip())
        if t.startswith("play "):
            return self._play_youtube_video(raw[5:].strip())

        # ----- timers -----
        if re.search(r"\b(cancel|stop|clear|delete)\b.*\b(timers?|reminders?)\b", t):
            return self._cancel_timers()
        t_num = _words_to_numbers(t)
        m_timer = re.search(
            r"(?:set|start|create)?\s*(?:a\s+)?timer(?:\s+for)?\s+(\d+(?:\.\d+)?)\s*"
            r"(seconds?|secs?|minutes?|mins?|hours?|hrs?)?", t_num,
        )
        if not m_timer:
            m_timer = re.search(
                r"remind me in\s+(\d+(?:\.\d+)?)\s*(seconds?|secs?|minutes?|mins?|hours?|hrs?)", t_num,
            )
        if m_timer:
            # avoid matching "what is a timer"
            num = float(m_timer.group(1))
            unit = (m_timer.group(2) or "minute").lower()
            if unit.startswith("s"):
                secs, uname = num, "second"
            elif unit.startswith("h"):
                secs, uname = num * 3600, "hour"
            else:
                secs, uname = num * 60, "minute"
            if secs <= 0:
                return "Please give me a positive duration."
            if secs > 86400:
                return "I can only set timers up to 24 hours."
            label = f"{num:g} {uname}{'' if num == 1 else 's'}"
            return self._set_timer(secs, label)

        # ----- screenshots -----
        if re.search(r"\b(?:take|capture|grab|make)?\s*(?:a\s+)?screenshot\b|\bcapture (?:the )?screen\b", t):
            return self._screenshot()

        # ----- volume -----
        if re.search(r"\b(volume|mute|unmute|louder|quieter)\b", t) or t == "sound":
            ans = self._volume_command(t)
            if ans:
                return ans

        # ----- system status -----
        status_kind = None
        if re.search(r"\bbattery\b|\bcharging\b", t):
            status_kind = "battery"
        elif re.search(r"\b(?:memory|ram)\b", t) and re.search(r"\b(?:usage|using|used|free|status|how much|left|available)\b", t):
            status_kind = "memory"
        elif re.search(r"\bcpu\b", t) and re.search(r"\b(?:usage|load|status|using|how much)\b", t):
            status_kind = "cpu"
        elif "uptime" in t or re.search(r"how long has (?:the|this) system", t):
            status_kind = "uptime"
        elif t in {"status", "system status", "system info", "system information", "check status", "system stats", "system stat"}:
            status_kind = "all"
        elif "system" in t and re.search(r"\b(info|information|status|stats)\b", t):
            status_kind = "all"
        if status_kind:
            return self._system_status(status_kind)

        # ----- power actions -----
        m_power = re.fullmatch(
            r"(?:shutdown|power off|turn off (?:the )?(?:pc|computer|system|laptop)|"
            r"reboot(?: (?:the )?(?:pc|computer|system|laptop))?|"
            r"restart(?: (?:the )?(?:pc|computer|system|laptop))?|"
            r"suspend(?: (?:the )?(?:pc|computer|system|laptop))?|sleep|"
            r"lock(?: (?:the )?screen| session)?)", t,
        )
        if m_power:
            action = m_power.group(0)
            if action.startswith("lock"):
                return self._execute_power("lock")
            if action.startswith(("shutdown", "power off", "turn off")):
                act, verb = "shutdown", "shut down"
            elif action.startswith(("reboot", "restart")):
                act, verb = "reboot", "reboot"
            elif action.startswith("suspend"):
                act, verb = "suspend", "suspend"
            else:
                act, verb = "suspend", "sleep"
            self.context["pending_action"] = act
            return f"Are you sure you want to {verb} the system? Say yes to confirm or no to cancel."

        # ----- open apps / websites -----
        open_match = re.match(r"^(?:open|launch|start|run)\s+(.+)$", t)
        if open_match:
            target = open_match.group(1).strip()
            target = re.sub(r"^(?:the\s+)?(?:app|application)\s+", "", target)
            low = target.lower()
            # strip trailing "app"/"browser" descriptors for shortcut lookup
            if low in SITE_SHORTCUTS:
                webbrowser.open(SITE_SHORTCUTS[low])
                return f"Opening {target.title()}."
            if low.startswith(("http://", "https://")):
                webbrowser.open(target)
                return f"Opening {target}."
            if re.fullmatch(r"(?:www\.)?[a-z0-9-]+(?:\.[a-z0-9-]+)+(?:/\S*)?", low):
                url = target if target.startswith("http") else "https://" + target
                webbrowser.open(url)
                return f"Opening {target}."
            ok, msg = self._open_app(target)
            return msg

        # ----- web search -----
        m_search = re.match(r"^(?:search|google|look up|lookup)\s+(?:the web\s+|online\s+|on google\s+)?(?:for\s+)?(.+)$", t)
        if m_search:
            query = m_search.group(1).strip()
            if query.lower().startswith("wikipedia "):
                title, extract = self._wiki_summary(query[10:].strip())
                if extract:
                    self.context["last_topic"] = "info"
                    self.context["last_subject"] = title or query
                    return extract
            webbrowser.open(f"https://www.google.com/search?q={quote_plus(query)}")
            self.context["last_topic"] = "search"
            self.context["last_subject"] = query
            return f"Searching the web for '{query}'."

        # ----- capitals -----
        m_cap = re.search(r"(?:what is|what's|tell me|say)?\s*(?:the\s+)?capital of\s+(.+)$", t)
        if m_cap:
            subject = m_cap.group(1).strip(" ?.!")
            if subject:
                return self._answer_capital(subject)

        # ----- Q&A (Wikipedia / DuckDuckGo / local facts) -----
        info_topic = None
        for pat in [
            r"^who (?:is|was|are)\s+(.+)$",
            r"^what (?:is|was|are)\s+(.+)$",
            r"^where (?:is|was|are)\s+(.+)$",
            r"^tell me about\s+(.+)$",
            r"^define\s+(.+)$",
            r"^meaning of\s+(.+)$",
            r"^explain\s+(.+)$",
        ]:
            m_info = re.match(pat, t)
            if m_info:
                info_topic = m_info.group(1).strip(" ?.!")
                break
        if info_topic:
            return self._answer_info(info_topic)

        # ----- jokes -----
        if "joke" in t:
            jokes = [
                "Why do programmers prefer dark mode? Because light attracts bugs.",
                "I told my computer I needed a break, and it said: no problem, I'll go to sleep.",
                "There are 10 kinds of people in the world: those who understand binary and those who don't.",
                "Why did the developer go broke? Because he used up all his cache.",
                "Why was the computer cold? It left its Windows open.",
                "I would tell you a UDP joke, but you might not get it.",
            ]
            return jokes[int(time.time()) % len(jokes)]

        # ----- fallback -----
        if re.match(r"^(who|what|where|when|why|how)\b", t):
            webbrowser.open(f"https://www.google.com/search?q={quote_plus(raw)}")
            self.context["last_topic"] = "search"
            self.context["last_subject"] = raw
            return f"I'm not sure about that, so I opened a web search for: '{raw}'."

        return (
            "I didn't understand that. Try 'what time is it', 'weather in Delhi', "
            "'set a timer for 5 minutes', 'play lofi on youtube music', 'open firefox', "
            "or type 'help' to see everything I can do."
        )


# ---------------------------------------------------------------------------
# Animated circular Tkinter UI
# ---------------------------------------------------------------------------

class CircularUI:
    def __init__(self, root: tk.Tk, assistant: JarvisAssistant):
        self.root = root
        self.assistant = assistant
        self.root.title(f"{APP_NAME} — Personal Assistant")
        self.root.geometry("920x820")
        self.root.minsize(840, 740)
        self.root.configure(bg=BG)
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)

        self.angle = 0.0
        self.angle2 = 0.0
        self.pulse = 0.0
        self.pulse_dir = 1
        self.tick = 0
        self.state = "idle"
        self.listening = False
        self.voice_enabled = bool(assistant.settings.get("voice_enabled", True))
        self.msg_queue: queue.Queue = queue.Queue()
        self._speech_token = 0
        self._rss_mb = 0

        self._build_ui()
        self._animate()
        self._process_queue()
        self.refresh_mics()
        self._greet()

        self.root.bind("<Escape>", lambda e: self.on_stop())
        self.root.bind("<Control-l>", lambda e: self.on_clear())

    # ---------------- ui construction ----------------

    def _build_ui(self):
        title_font = tkfont.Font(family="DejaVu Sans", size=28, weight="bold")
        subtitle_font = tkfont.Font(family="DejaVu Sans", size=10)

        # Header
        header = tk.Frame(self.root, bg=BG)
        header.pack(fill="x", padx=20, pady=(14, 0))
        tk.Label(header, text="JARVIS", font=title_font, fg=CYAN, bg=BG).pack(side="left")
        tk.Label(header, text="  Personal Assistant", font=subtitle_font, fg=MUTED, bg=BG).pack(
            side="left", pady=(14, 0)
        )
        self.status_var = tk.StringVar(value="● ONLINE")
        tk.Label(header, textvariable=self.status_var, font=("DejaVu Sans", 10, "bold"),
                 fg=ACCENT, bg=BG).pack(side="right", pady=(14, 0))

        # Main content
        main = tk.Frame(self.root, bg=BG)
        main.pack(fill="both", expand=True, padx=20, pady=8)

        # Left: circular animation
        left = tk.Frame(main, bg=BG)
        left.pack(side="left", fill="both", expand=False)
        self.canvas = tk.Canvas(left, width=460, height=460, bg=BG, highlightthickness=0)
        self.canvas.pack(pady=(4, 2))
        self.state_var = tk.StringVar(value="Ready for your command.")
        tk.Label(left, textvariable=self.state_var, font=("DejaVu Sans", 10),
                 fg=MUTED, bg=BG, wraplength=450, justify="center").pack(pady=(0, 4))

        # Right: conversation log
        right = tk.Frame(main, bg=PANEL, highlightthickness=1, highlightbackground="#163044")
        right.pack(side="right", fill="both", expand=True, padx=(16, 0))

        console_head = tk.Frame(right, bg=PANEL)
        console_head.pack(fill="x", padx=10, pady=(8, 4))
        tk.Label(console_head, text="CONSOLE", font=("DejaVu Sans", 10, "bold"),
                 fg=CYAN, bg=PANEL).pack(side="left", padx=(2, 0))
        clear_btn = tk.Button(
            console_head, text="CLEAR", command=self.on_clear,
            font=("DejaVu Sans", 8, "bold"), bg="#103042", fg=CYAN,
            activebackground="#1a4d66", activeforeground=CYAN_GLOW,
            relief="flat", padx=8, pady=4,
        )
        clear_btn.pack(side="right", padx=(4, 0))
        stop_btn = tk.Button(
            console_head, text="STOP", command=self.on_stop,
            font=("DejaVu Sans", 8, "bold"), bg="#103042", fg=WARN,
            activebackground="#1a4d66", activeforeground=WARN,
            relief="flat", padx=8, pady=4,
        )
        stop_btn.pack(side="right")

        log_frame = tk.Frame(right, bg=PANEL)
        log_frame.pack(fill="both", expand=True, padx=10, pady=(0, 10))
        self.log = tk.Text(
            log_frame, wrap="word", bg="#08131d", fg=TEXT,
            insertbackground=CYAN, relief="flat",
            font=("DejaVu Sans Mono", 9), padx=10, pady=10,
            state="disabled", height=20, width=42,
        )
        self.log.pack(side="left", fill="both", expand=True)
        scroll = tk.Scrollbar(log_frame, command=self.log.yview)
        scroll.pack(side="right", fill="y")
        self.log.configure(yscrollcommand=scroll.set)
        self.log.tag_configure("user", foreground="#8ff0ff")
        self.log.tag_configure("jarvis", foreground="#7dffb2")
        self.log.tag_configure("system", foreground="#ffcc88")
        self.log.tag_configure("time", foreground="#5f8ea0")

        # Microphone selector bar
        mic_bar = tk.Frame(self.root, bg=BG)
        mic_bar.pack(fill="x", padx=20, pady=(6, 6))
        tk.Label(mic_bar, text="MICROPHONE:", font=("DejaVu Sans", 9, "bold"),
                 fg=MUTED, bg=BG).pack(side="left")
        self.mic_var = tk.StringVar(value="Default (system)")
        self.mic_menu = tk.OptionMenu(mic_bar, self.mic_var, "Default (system)")
        self.mic_menu.configure(
            font=("DejaVu Sans", 9), bg=PANEL, fg=TEXT,
            activebackground="#1a4d66", activeforeground=CYAN_GLOW,
            highlightthickness=0, relief="flat", bd=0, anchor="w",
        )
        self.mic_menu["menu"].configure(bg=PANEL, fg=TEXT)
        self.mic_menu.pack(side="left", padx=(8, 8), fill="x", expand=True)
        self.mic_refresh_btn = tk.Button(
            mic_bar, text="REFRESH MICS", command=self.refresh_mics,
            font=("DejaVu Sans", 8, "bold"), bg="#103042", fg=CYAN,
            activebackground="#1a4d66", activeforeground=CYAN_GLOW,
            relief="flat", padx=8, pady=6,
        )
        self.mic_refresh_btn.pack(side="left")
        self.mic_name_map = {"Default (system)": None}

        # Input row
        bottom = tk.Frame(self.root, bg=BG)
        bottom.pack(fill="x", padx=20, pady=(0, 8))
        input_wrap = tk.Frame(bottom, bg=PANEL, highlightthickness=1, highlightbackground="#1d425a")
        input_wrap.pack(side="left", fill="x", expand=True)
        self.entry = tk.Entry(
            input_wrap, font=("DejaVu Sans", 12), bg=PANEL, fg=TEXT,
            insertbackground=CYAN, relief="flat",
        )
        self.entry.pack(fill="x", padx=12, pady=12)
        self.entry.bind("<Return>", lambda e: self.on_send())
        self.entry.focus_set()

        btn_frame = tk.Frame(bottom, bg=BG)
        btn_frame.pack(side="right", padx=(10, 0))
        self.mic_btn = tk.Button(
            btn_frame, text="MIC", command=self.on_mic,
            font=("DejaVu Sans", 9, "bold"), bg="#103042", fg=CYAN,
            activebackground="#1a4d66", activeforeground=CYAN_GLOW,
            relief="flat", padx=12, pady=10,
        )
        self.mic_btn.pack(side="left", padx=(0, 8))
        self.voice_btn = tk.Button(
            btn_frame, text=f"VOICE: {'ON' if self.voice_enabled else 'OFF'}",
            command=self.toggle_voice,
            font=("DejaVu Sans", 9, "bold"), bg="#103042", fg=CYAN,
            activebackground="#1a4d66", activeforeground=CYAN_GLOW,
            relief="flat", padx=10, pady=10,
        )
        self.voice_btn.pack(side="left", padx=(0, 8))
        send_btn = tk.Button(
            btn_frame, text="SEND", command=self.on_send,
            font=("DejaVu Sans", 10, "bold"), bg="#0f6a86", fg="white",
            activebackground="#1590b5", activeforeground="white",
            relief="flat", padx=18, pady=10,
        )
        send_btn.pack(side="left")

        # Hint
        hint = tk.Label(
            self.root,
            text='Try: "weather in Delhi"  |  "what is quantum computing"  |  "set a timer for 5 minutes"  |  '
                 '"play lofi on youtube music"  |  "open firefox"  |  Press MIC to speak',
            font=("DejaVu Sans", 8), fg="#5f8ea0", bg=BG,
        )
        hint.pack(pady=(0, 10))

    # ---------------- logging / states ----------------

    def _log_message(self, sender: str, message: str, tag: str):
        self.log.configure(state="normal")
        ts = datetime.now().strftime("%H:%M:%S")
        self.log.insert("end", f"[{ts}] ", "time")
        self.log.insert("end", f"{sender}: ", tag)
        self.log.insert("end", f"{message}\n\n")
        # keep console from growing forever
        try:
            lines = int(self.log.index("end-1c").split(".")[0])
            if lines > 500:
                self.log.delete("1.0", "60.0")
        except Exception:
            pass
        self.log.configure(state="disabled")
        self.log.see("end")

    def _set_state(self, state: str, detail: str | None = None):
        self.state = state
        if detail is not None:
            self.state_var.set(detail)

    def _greet(self):
        name = self.assistant.context.get("user_name")
        msg = f"Systems online. Welcome back, {name}." if name else "Systems online. I am Jarvis."
        self._log_message("Jarvis", f"{msg} Type a command or press MIC to speak.", "jarvis")
        self._set_state("idle", "Ready for your command.")
        if self.voice_enabled:
            self._speak_with_token(f"{msg} How can I help you?")

    def _speak_with_token(self, text: str):
        self._speech_token += 1
        tok = self._speech_token
        self._set_state("speaking", "Speaking...")
        self.assistant.speak(text, on_done=lambda t=tok: self.msg_queue.put(("speech_done", t)))

    # ---------------- input handling ----------------

    def submit_text(self, text: str, source: str = "text"):
        text = text.strip()
        if not text:
            return
        corrected = self.assistant.correct_text(text)
        show = corrected if corrected else text
        label = "You (voice)" if source == "voice" else "You"
        if corrected and corrected.lower() != text.lower():
            self._log_message(label, f"{text}  [corrected: {show}]", "user")
        else:
            self._log_message(label, show, "user")

        self.assistant.stop_speaking()
        self._set_state("thinking", "Processing...")

        def worker():
            try:
                response = self.assistant.handle_command(show)
            except Exception as e:
                response = f"An error occurred: {e}"
            self.msg_queue.put(("reply", response))

        threading.Thread(target=worker, daemon=True).start()

    def on_send(self):
        text = self.entry.get().strip()
        if not text:
            return
        self.entry.delete(0, "end")
        self.submit_text(text, source="text")

    def on_mic(self):
        if self.listening:
            self.assistant.cancel_listening()
            return
        self.assistant.stop_speaking()
        self._speech_token += 1  # invalidate pending speech_done
        self.listening = True
        self.mic_btn.configure(text="STOP", bg="#7a2f2f")
        selected_label = self.mic_var.get() if hasattr(self, "mic_var") else "Default (system)"
        device = self.mic_name_map.get(selected_label) if hasattr(self, "mic_name_map") else None
        self._set_state("listening", "Listening... speak normally, I will detect when you pause.")
        self._log_message("System", f'Listening... [mic: {selected_label}]', "system")

        def worker():
            try:
                ok, result = self.assistant.listen(
                    max_seconds=16.0, wait_speech=7.0, silence_end=1.2,
                    device=device,
                    on_partial=lambda p: self.msg_queue.put(("partial", p)),
                )
            except Exception as e:
                ok, result = False, f"Mic error: {e}"
            self.msg_queue.put(("mic_result", (ok, result)))

        threading.Thread(target=worker, daemon=True).start()

    def _handle_mic_result(self, ok: bool, result: str):
        self.listening = False
        self.mic_btn.configure(text="MIC", bg="#103042")
        if not ok:
            self._set_state("idle", "Ready for your command.")
            self._log_message("System", result, "system")
            return
        self._log_message("System", f'Heard: "{result}"', "system")
        self.submit_text(result, source="voice")

    def _handle_response(self, response: str):
        if response == "__EXIT__":
            msg = "Goodbye. Shutting down."
            self._log_message("Jarvis", msg, "jarvis")
            self._set_state("idle", "Shutting down...")
            self.assistant.stop_speaking()
            if self.voice_enabled:
                self._speak_with_token(msg)
            self.root.after(2500, self.on_close)
            return

        silent = False
        if response.startswith("__SILENT__"):
            silent = True
            response = response[len("__SILENT__"):]
        if response.startswith("__CLEAR__"):
            self.log.configure(state="normal")
            self.log.delete("1.0", "end")
            self.log.configure(state="disabled")
            response = response[len("__CLEAR__"):]

        self._log_message("Jarvis", response, "jarvis")
        if silent or not self.voice_enabled:
            self._set_state("idle", "Ready for your command.")
            return
        self._speak_with_token(response)

    def refresh_mics(self):
        try:
            sources = self.assistant.list_microphones()
        except Exception:
            sources = []
        menu = self.mic_menu["menu"]
        menu.delete(0, "end")
        self.mic_name_map = {"Default (system)": None}
        menu.add_command(label="Default (system)", command=lambda v="Default (system)": self._select_mic(v))
        for s in sources:
            label = s["description"]
            base = label
            n = 2
            while label in self.mic_name_map:
                label = f"{base} ({n})"
                n += 1
            self.mic_name_map[label] = s["name"]
            menu.add_command(label=label, command=lambda v=label: self._select_mic(v))
        # restore saved mic if available
        saved = self.assistant.settings.get("mic_name") or ""
        restored = False
        if saved:
            for lbl, dev in self.mic_name_map.items():
                if dev == saved:
                    self.mic_var.set(lbl)
                    restored = True
                    break
        if not restored and self.mic_var.get() not in self.mic_name_map:
            self.mic_var.set("Default (system)")
        self._log_message("System", f"Found {len(sources)} microphone source(s).", "system")

    def _select_mic(self, label: str):
        self.mic_var.set(label)
        self.assistant.save_settings(mic_name=self.mic_name_map.get(label) or "")

    def toggle_voice(self):
        self.voice_enabled = not self.voice_enabled
        self.voice_btn.configure(text=f"VOICE: {'ON' if self.voice_enabled else 'OFF'}")
        self.assistant.save_settings(voice_enabled=self.voice_enabled)
        if not self.voice_enabled:
            self.assistant.stop_speaking()
            self._speech_token += 1
            if self.state == "speaking":
                self._set_state("idle", "Voice disabled.")
        else:
            self._set_state("idle", "Voice enabled.")

    def on_stop(self):
        self.assistant.stop_speaking()
        self._speech_token += 1
        if self.listening:
            self.assistant.cancel_listening()
        if self.state == "speaking":
            self._set_state("idle", "Stopped.")
        elif self.state == "listening":
            self._set_state("idle", "Listening cancelled.")

    def on_clear(self):
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.configure(state="disabled")
        self.assistant.reset_context()
        self._set_state("idle", "Conversation cleared.")

    # ---------------- queue pump ----------------

    def _process_queue(self):
        try:
            while True:
                kind, payload = self.msg_queue.get_nowait()
                if kind == "reply":
                    self._handle_response(payload)
                elif kind == "partial":
                    if self.listening:
                        self.state_var.set(f'Listening... "{payload}"')
                elif kind == "mic_result":
                    ok, result = payload
                    self._handle_mic_result(ok, result)
                elif kind == "speech_done":
                    if payload == self._speech_token and self.state == "speaking":
                        self._set_state("idle", "Ready for your command.")
        except queue.Empty:
            pass
        except Exception:
            pass
        self.root.after(50, self._process_queue)

    # ---------------- animation ----------------

    def _read_rss(self) -> int:
        try:
            with open("/proc/self/statm") as f:
                pages = int(f.read().split()[1])
            return int(pages * os.sysconf("SC_PAGE_SIZE") / (1024 * 1024))
        except Exception:
            return self._rss_mb

    def _animate(self):
        self.tick += 1
        if self.tick % 30 == 0:
            self._rss_mb = self._read_rss()
        speed = {"idle": 1.5, "thinking": 4.2, "listening": 3.2, "speaking": 3.6}.get(self.state, 1.5)
        self.angle = (self.angle + speed) % 360
        self.angle2 = (self.angle2 - speed * 0.7) % 360
        pulse_speed = {"idle": 0.055, "thinking": 0.11, "listening": 0.1, "speaking": 0.14}.get(self.state, 0.055)
        self.pulse += pulse_speed * self.pulse_dir
        if self.pulse >= 1.0:
            self.pulse = 1.0
            self.pulse_dir = -1
        elif self.pulse <= 0.0:
            self.pulse = 0.0
            self.pulse_dir = 1
        self._draw_circle()
        self.root.after(33, self._animate)  # ~30 FPS

    def _draw_circle(self):
        c = self.canvas
        c.delete("all")
        w = int(c["width"])
        h = int(c["height"])
        cx, cy = w // 2, h // 2
        base_r = min(w, h) // 2 - 20
        pal = STATE_COLORS.get(self.state, STATE_COLORS["idle"])
        ring, arc, core, glow = pal["ring"], pal["arc"], pal["core"], pal["glow"]
        st = self.state

        # subtle backdrop rings
        for r_off, col, wd in [(0, "#0f2a3a", 2), (-18, "#103446", 1), (-36, "#123c50", 1)]:
            r = base_r + r_off
            c.create_oval(cx - r, cy - r, cx + r, cy + r, outline=col, width=wd)

        # outer rotating arc segments
        r = base_r
        for i in range(0, 360, 30):
            major = (i % 90 == 0)
            c.create_arc(
                cx - r, cy - r, cx + r, cy + r, start=self.angle + i,
                extent=14 if major else 7, style="arc",
                outline=ring if major else arc, width=3 if major else 2,
            )

        # tick marks
        rt_out, rt_in = base_r - 8, base_r - 16
        for i in range(0, 360, 6):
            rad = math.radians(i + self.angle * 0.25)
            major = (i % 30 == 0)
            c.create_line(
                cx + rt_in * math.cos(rad), cy + rt_in * math.sin(rad),
                cx + rt_out * math.cos(rad), cy + rt_out * math.sin(rad),
                fill=ring if major else "#154458", width=1,
            )

        # second counter-rotating ring
        r2 = base_r - 30
        for i in range(0, 360, 45):
            c.create_arc(
                cx - r2, cy - r2, cx + r2, cy + r2, start=self.angle2 + i,
                extent=18, style="arc", outline=arc, width=2,
            )

        # audio bars ring (active states only)
        if st in ("listening", "speaking", "thinking"):
            nbars = 54
            r_in = base_r - 106
            for i in range(nbars):
                a = math.radians(i * (360.0 / nbars) + self.angle * 0.6)
                if st == "thinking":
                    amp = 0.25 + 0.2 * abs(math.sin(self.tick * 0.15 + i * 0.3))
                else:
                    wave = abs(math.sin(self.tick * 0.20 + i * 0.6)) * abs(math.sin(self.tick * 0.07 + i * 1.7))
                    amp = 0.15 + 0.85 * wave
                length = 4 + amp * 30
                x1 = cx + r_in * math.cos(a)
                y1 = cy + r_in * math.sin(a)
                x2 = cx + (r_in + length) * math.cos(a)
                y2 = cy + (r_in + length) * math.sin(a)
                c.create_line(x1, y1, x2, y2, fill=ring if amp > 0.45 else arc, width=2)

        # pulsing core with layered glow
        pulse_r = 72 + int(self.pulse * 14)
        for extra in (16, 9, 4):
            rr = pulse_r + extra
            c.create_oval(cx - rr, cy - rr, cx + rr, cy + rr, outline="", fill=glow)
        c.create_oval(cx - pulse_r, cy - pulse_r, cx + pulse_r, cy + pulse_r,
                      outline=core, width=3, fill="#0d2430")
        ir = pulse_r - 14
        c.create_oval(cx - ir, cy - ir, cx + ir, cy + ir, outline=arc, width=1)
        dot_r = 8 + int(self.pulse * 4)
        c.create_oval(cx - dot_r, cy - dot_r, cx + dot_r, cy + dot_r, fill=core, outline="")
        c.create_text(cx, cy + 32, text="JARVIS", fill="#8fefff", font=("DejaVu Sans", 11, "bold"))
        c.create_text(cx, cy + 50, text=st.upper(), fill=pal["accent"], font=("DejaVu Sans", 8, "bold"))

        # orbiting particles
        for n in range(3):
            a = math.radians(self.angle * (1.5 + n * 0.2) + n * 120)
            orbit_r = base_r - 54
            px = cx + orbit_r * math.cos(a)
            py = cy + orbit_r * math.sin(a)
            pr = 4 if n == 0 else 3
            c.create_oval(px - pr, py - pr, px + pr, py + pr, fill=core, outline="")

        # scan line
        y_line = cy + int((self.pulse - 0.5) * (pulse_r * 1.2))
        x_span = int(math.sqrt(max(0, pulse_r * pulse_r - (y_line - cy) ** 2))) - 6
        if x_span > 0:
            c.create_line(cx - x_span, y_line, cx + x_span, y_line, fill=core, width=1)

        # corner labels
        c.create_text(20, h - 16, text="SYS: ACTIVE", fill="#3a7f95", font=("DejaVu Sans", 8), anchor="w")
        c.create_text(w - 20, h - 16, text=f"RAM: {self._rss_mb} MB", fill="#3a7f95",
                      font=("DejaVu Sans", 8), anchor="e")

    def on_close(self):
        try:
            self.assistant.cancel_listening()
            self.assistant.stop_speaking()
            self.assistant.save_settings(voice_enabled=self.voice_enabled)
        except Exception:
            pass
        try:
            self.root.destroy()
        except Exception:
            pass


def main():
    root = tk.Tk()
    try:
        root.tk.call("tk", "appname", APP_NAME)
    except Exception:
        pass
    assistant = JarvisAssistant()
    CircularUI(root, assistant)
    root.mainloop()


if __name__ == "__main__":
    main()
