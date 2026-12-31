"""Offline speech: engines (Piper, Flite), sentence splitting and playback."""

import atexit
import ctypes
import json
import re
import subprocess
import tempfile
import threading
import wave
from concurrent.futures import ThreadPoolExecutor
from ctypes import POINTER, Structure, c_char_p, c_float, c_int, c_short, c_void_p, cast
from dataclasses import dataclass
from pathlib import Path

import gi

gi.require_version("Gst", "1.0")
from gi.repository import GLib, Gst

Gst.init(None)


@dataclass
class Clip:
    """Mono 16-bit audio."""
    pcm: bytes
    rate: int


@dataclass(frozen=True)
class Voice:
    id: str        # e.g. "flite:slt" or "piper:en_US-john-medium"
    name: str
    language: str  # e.g. "en-us"


# --------------------------------------------------------------------- Flite

class _FliteVoice(Structure):
    _fields_ = [("name", c_char_p), ("features", c_void_p)]


class _FliteWave(Structure):
    _fields_ = [("type", c_char_p), ("sample_rate", c_int), ("num_samples", c_int),
                ("num_channels", c_int), ("samples", POINTER(c_short))]


class Flite:
    """English only, less natural than Piper, but needs no download."""

    VOICES = {
        "slt": ("Sally (US, natural)", "en-us"),
        "rms": ("Robert (US, natural)", "en-us"),
    }
    # Flite only understands ASCII, so swap common typography one-for-one.
    ASCII = str.maketrans("‘’“”–—…\u00a0", "''\"\"--. ")

    def __init__(self):
        def load(name):
            return ctypes.CDLL(f"lib{name}.so.1", mode=ctypes.RTLD_GLOBAL)

        self.lib = lib = load("flite")
        english, lexicon = load("flite_usenglish"), load("flite_cmulex")
        lib.flite_init()
        lib.flite_add_lang.argtypes = [c_char_p, c_void_p, c_void_p]
        for code in (b"eng", b"usenglish"):
            lib.flite_add_lang(code, cast(english.usenglish_init, c_void_p),
                               cast(lexicon.cmulex_init, c_void_p))
        lib.flite_text_to_wave.argtypes = [c_char_p, c_void_p]
        lib.flite_text_to_wave.restype = POINTER(_FliteWave)
        lib.delete_wave.argtypes = [POINTER(_FliteWave)]
        lib.delete_wave.restype = None
        lib.feat_set_float.argtypes = [c_void_p, c_char_p, c_float]
        lib.feat_set_float.restype = None

        self.loaded = {}
        for key in self.VOICES:
            try:
                register = getattr(load(f"flite_cmu_us_{key}"), f"register_cmu_us_{key}")
            except (OSError, AttributeError):
                continue
            register.argtypes, register.restype = [c_char_p], POINTER(_FliteVoice)
            voice = register(None)
            if voice:
                self.loaded[key] = voice

    def voices(self):
        return [Voice(f"flite:{k}", *self.VOICES[k]) for k in self.loaded]

    def synthesize(self, text, key, speed):
        voice = self.loaded[key]
        self.lib.feat_set_float(voice.contents.features, b"duration_stretch", 1 / speed)
        plain = text.translate(self.ASCII).encode("ascii", "replace").replace(b"?" * 2, b" ")
        wave = self.lib.flite_text_to_wave(plain, voice)
        if not wave:
            raise RuntimeError("Flite could not speak this sentence")
        try:
            w = wave.contents
            return Clip(ctypes.string_at(w.samples, w.num_samples * 2), w.sample_rate)
        finally:
            self.lib.delete_wave(wave)


# --------------------------------------------------------------------- Piper

class Piper:
    """Neural voices, the most human sounding. Installed by get-voices.sh.

    Piper takes a moment to load a voice, so its process is kept running and is
    given one sentence at a time.
    """

    HOME = Path(GLib.get_user_data_dir()) / "lazyreader" / "piper"
    # Some models contain many speakers. These are the ones offered, by name.
    SPEAKERS = {"en_GB-vctk-medium": {"p335": ("New Zealand Woman", "en-NZ")}}
    RUNNING = 2  # reading and saving audio may use different voices

    def __init__(self):
        self.program = self.HOME / "engine" / "piper"
        self.models = {}
        if self.program.exists():
            for model in sorted((self.HOME / "voices").glob("*.onnx")):
                if Path(f"{model}.json").exists():
                    self.models[model.stem] = model
        self.processes = {}  # (voice, speed) -> Popen, least recently used first
        if self.models:
            self.folder = tempfile.TemporaryDirectory(prefix="lazyreader-")
            atexit.register(self.close)

    def voices(self):
        found = []
        for key in self.models:  # such as en_US-kristin-medium
            if key in self.SPEAKERS:
                for speaker, (title, language) in self.SPEAKERS[key].items():
                    found.append(Voice(f"piper:{key}:{speaker}",
                                       f"{title} ({language}, lifelike)", language.lower()))
                continue
            language, _, name = key.replace("_", "-", 1).rpartition("-")[0].rpartition("-")
            title = name.replace("_", " ").title()
            found.append(Voice(f"piper:{key}", f"{title} ({language}, lifelike)",
                               language.lower()))
        return found

    def _process(self, key, speed):
        process = self.processes.pop((key, speed), None)
        if process is None or process.poll() is not None:
            while len(self.processes) >= self.RUNNING:
                self._end(self.processes.pop(next(iter(self.processes))))
            process = subprocess.Popen(
                [self.program, "--model", self.models[key], "--json-input", "--quiet",
                 "--length_scale", f"{1 / speed:.3f}"],
                cwd=self.folder.name, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL)
        self.processes[key, speed] = process
        return process

    @staticmethod
    def _end(process):
        process.kill()
        process.communicate()

    def synthesize(self, text, key, speed):
        output = Path(self.folder.name) / "sentence.wav"
        key, _, speaker = key.partition(":")
        request = {"text": text, "output_file": str(output)}
        if speaker:
            config = json.loads(Path(f"{self.models[key]}.json").read_text("utf-8"))
            request["speaker_id"] = config["speaker_id_map"][speaker]
        process = self._process(key, speed)
        try:
            process.stdin.write(json.dumps(request).encode() + b"\n")
            process.stdin.flush()
            finished = process.stdout.readline()  # Piper prints the path when done
        except BrokenPipeError:
            finished = b""
        if not finished:
            self._end(self.processes.pop((key, speed)))
            raise RuntimeError("Piper stopped unexpectedly")
        with wave.open(str(output), "rb") as audio:
            clip = Clip(audio.readframes(audio.getnframes()), audio.getframerate())
        output.unlink()
        return clip

    def close(self):
        while self.processes:
            self._end(self.processes.popitem()[1])
        self.folder.cleanup()


class Synthesizer:
    """Every engine that is installed, behind one thread-safe method."""

    def __init__(self):
        self.lock = threading.Lock()  # the engines are not thread-safe
        self.engines = {}
        for name, engine in (("piper", Piper), ("flite", Flite)):
            try:
                self.engines[name] = engine()
            except (OSError, AttributeError) as error:
                print(f"lazyreader: {name} is unavailable: {error}")
        self.voices = [v for e in self.engines.values() for v in e.voices()]

    def synthesize(self, text, voice_id, speed):
        engine, key = voice_id.split(":", 1)
        text = re.sub(r"[\s\0]", " ", text)
        with self.lock:
            return self.engines[engine].synthesize(text, key, speed)


# --------------------------------------------------------- Sentence splitting

_ABBREVIATION = re.compile(
    r"(?:\b(?:Mr|Mrs|Ms|Dr|Prof|Sr|Jr|St|vs|etc|No|Fig|approx|e\.g|i\.e|cf|al)"
    r"|\b[A-Z])\.$")
_END = re.compile(r"[.!?…]+[\"'”’)\]]*(?=\s)|[。！？]+[”’」』）]*|\n")
_BULLET = re.compile(r"\s*(?:[-*•‣–]|\d+[.)])\s")
_WRAPPED_LINE = 45   # a line at least this long probably continues on the next one
_LONGEST = 400       # split monsters so speech starts quickly


def split_sentences(text):
    """Return (start, end) offsets of each speakable sentence in `text`."""
    cuts = [0]
    for match in _END.finditer(text):
        end = match.end()
        if match.group() == "\n":
            line = text[text.rfind("\n", 0, match.start()) + 1:match.start()]
            following = text[end:end + 40]
            wrapped = (len(line) >= _WRAPPED_LINE and following.split("\n")[0].strip()
                       and not _BULLET.match(following))
            if wrapped:
                continue
        elif match.group() == "." and _ABBREVIATION.search(text, max(0, end - 12), end):
            continue
        cuts.append(end)
    cuts.append(len(text))

    spans = []
    for start, end in zip(cuts, cuts[1:]):
        while end - start > _LONGEST:
            window = text[start:start + _LONGEST]
            cut = max(window.rfind(c) for c in ",;:，；、")
            if cut < _LONGEST // 3:
                cut = window.rfind(" ")
            if cut <= 0:
                cut = _LONGEST - 1
            spans.append((start, start + cut + 1))
            start += cut + 1
        spans.append((start, end))

    trimmed = []
    for start, end in spans:
        chunk = text[start:end]
        if any(c.isalnum() for c in chunk):
            start += len(chunk) - len(chunk.lstrip())
            trimmed.append((start, start + len(chunk.strip())))
    return trimmed


# ------------------------------------------------------------------- Playback

class Reader:
    """Speaks a list of sentences. Call it, and get called back, on the main thread."""

    SINK = "autoaudiosink"

    def __init__(self, synthesizer, on_sentence, on_state, on_error):
        self.synthesizer = synthesizer
        self.on_sentence = on_sentence
        self.on_state, self.on_error = on_state, on_error
        self.voice, self.speed = None, 1.0
        self.pool = ThreadPoolExecutor(1)
        self.text, self.spans, self.index = "", [], 0
        self.state = "stopped"  # or "playing" / "paused"
        self.clips = {}         # sentence index -> Future[Clip]
        self.generation = 0     # makes results from cancelled work ignorable
        self.pipeline = self.bus = None

    def start(self, text, spans, index=0):
        self._reset()
        self.text, self.spans, self.index = text, spans, index
        self._set_state("playing")
        self._load()

    def toggle_pause(self):
        if self.state == "playing":
            self._set_state("paused")
        elif self.state == "paused":
            self._set_state("playing")
        if self.pipeline:
            self.pipeline.set_state(self._gst_state())

    def stop(self):
        self._reset()
        if self.state != "stopped":
            self._set_state("stopped")

    def skip(self, step):
        if self.state != "stopped":
            index = self.index + step
            if index >= len(self.spans):
                self.stop()
            else:
                self._silence()
                self.index = max(0, index)
                self._load()

    def configure(self, voice, speed):
        """Change voice or speed; the current sentence restarts with the new ones."""
        if (voice, speed) == (self.voice, self.speed):
            return
        self.voice, self.speed = voice, speed
        if self.state != "stopped":
            self._reset()
            self._load()

    def _set_state(self, state):
        self.state = state
        self.on_state(state)

    def _gst_state(self):
        return Gst.State.PLAYING if self.state == "playing" else Gst.State.PAUSED

    def _silence(self):
        self.generation += 1
        if self.pipeline:
            self.bus.remove_signal_watch()
            self.pipeline.set_state(Gst.State.NULL)
            self.pipeline = self.bus = None

    def _reset(self):
        self._silence()
        for future in self.clips.values():
            future.cancel()
        self.clips = {}

    def _clip(self, index):
        if index not in self.clips:
            start, end = self.spans[index]
            self.clips[index] = self.pool.submit(
                self.synthesizer.synthesize, self.text[start:end], self.voice, self.speed)
        return self.clips[index]

    def _load(self):
        self.on_sentence(*self.spans[self.index])
        generation = self.generation
        for old in [i for i in self.clips if not self.index <= i <= self.index + 1]:
            self.clips.pop(old).cancel()
        self._clip(self.index).add_done_callback(
            lambda future: GLib.idle_add(self._play, generation, future))

    def _play(self, generation, future):
        if generation != self.generation or future.cancelled():
            return
        if future.exception():
            self._fail(str(future.exception()))
            return
        if self.index + 1 < len(self.spans):
            self._clip(self.index + 1)  # prepare the next one while this one plays
        clip = future.result()
        if not clip.pcm:
            self._advance()
            return
        self.pipeline = Gst.parse_launch(
            "appsrc name=source format=time ! audioconvert ! audioresample ! " + self.SINK)
        source = self.pipeline.get_by_name("source")
        source.set_property("caps", Gst.Caps.from_string(
            f"audio/x-raw,format=S16LE,layout=interleaved,channels=1,rate={clip.rate}"))
        self.bus = self.pipeline.get_bus()
        self.bus.add_signal_watch()
        self.bus.connect("message::eos", lambda *_: self._advance())
        self.bus.connect("message::error", lambda _, m: self._fail(m.parse_error()[0].message))
        buffer = Gst.Buffer.new_wrapped(clip.pcm)
        buffer.pts = 0
        buffer.duration = len(clip.pcm) // 2 * Gst.SECOND // clip.rate
        source.emit("push-buffer", buffer)
        source.emit("end-of-stream")
        self.pipeline.set_state(self._gst_state())

    def _advance(self):
        self.skip(1)

    def _fail(self, message):
        self.stop()
        self.on_error(message)
