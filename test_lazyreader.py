"""Run with: python3 -m unittest. Piper tests are skipped until get-voices.sh has run."""

import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from gi.repository import GLib

from documents import read_document
from speech import Reader, Synthesizer, split_sentences


def sentences(text):
    return [text[a:b] for a, b in split_sentences(text)]


class Splitting(unittest.TestCase):
    def test_sentences_and_abbreviations(self):
        self.assertEqual(sentences("Dr. Who left. Did he? Yes!"),
                         ["Dr. Who left.", "Did he?", "Yes!"])

    def test_wrapped_lines_join_but_headings_do_not(self):
        line = "This line is long enough that it was clearly wrapped"
        self.assertEqual(sentences(f"Title\n{line}\nby hand."), ["Title", f"{line}\nby hand."])

    def test_long_and_silent_text(self):
        self.assertTrue(all(len(s) <= 400 for s in sentences("word " * 500)))
        self.assertEqual("".join(sentences("x" * 1000)), "x" * 1000)
        self.assertEqual(sentences(" ... \n --- "), [])


class Speaking(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.synth = Synthesizer()

    @classmethod
    def tearDownClass(cls):
        piper = cls.synth.engines.get("piper")
        if piper and piper.models:
            piper.close()

    def piper_voice(self, ending=""):
        for voice in self.synth.voices:
            if voice.id.startswith("piper:") and voice.id.endswith(ending):
                return voice.id
        self.skipTest("run get-voices.sh first")

    def test_every_voice_makes_sound_and_obeys_speed(self):
        self.assertTrue(self.synth.voices)
        for voice in self.synth.voices:
            with self.subTest(voice.id):
                slow, fast = (self.synth.synthesize("One two three four five six.", voice.id, s)
                              for s in (0.5, 2.0))
                self.assertTrue(any(fast.pcm))
                self.assertGreater(len(slow.pcm), len(fast.pcm) * 2)

    def test_piper_restarts_after_a_crash(self):
        voice, piper = self.piper_voice("-medium"), self.synth.engines["piper"]
        for speed in (1.0, 1.5, 2.0):
            self.synth.synthesize("Hello.", voice, speed)
        self.assertLessEqual(len(piper.processes), piper.RUNNING)
        process = piper.processes[voice.split(":")[1], 2.0]
        process.kill()
        process.wait()
        self.assertTrue(any(self.synth.synthesize('Say "hi" – café.', voice, 2.0).pcm))

    def test_piper_speaker_is_selected(self):
        voice = self.piper_voice(":p335")
        with mock.patch("speech.json.dumps", wraps=json.dumps) as dumps:
            self.assertTrue(any(self.synth.synthesize("Hello there.", voice, 1.0).pcm))
        self.assertEqual(dumps.call_args.args[0]["speaker_id"], 42)

    def test_playback_pause_and_skip(self):
        loop, seen, states, errors = GLib.MainLoop(), [], [], []
        seen_while_paused = []

        def on_state(state):
            states.append(state)
            if state == "stopped":
                loop.quit()

        text = "First one. Second one. Third one. Fourth one."
        reader = Reader(self.synth, lambda a, b: seen.append(text[a:b]), on_state, errors.append)
        reader.SINK = "fakesink sync=true"
        reader.configure("flite:slt", 1.0)
        reader.start(text, split_sentences(text))
        for delay, step in ((150, reader.toggle_pause),
                            (600, lambda: seen_while_paused.extend(seen)),
                            (700, reader.toggle_pause),
                            (750, lambda: reader.skip(1))):
            GLib.timeout_add(delay, step)
        guard = GLib.timeout_add_seconds(20, loop.quit)
        loop.run()
        GLib.source_remove(guard)
        self.assertEqual(errors, [])
        self.assertEqual(states, ["playing", "paused", "playing", "stopped"])
        self.assertEqual(seen_while_paused, ["First one."])
        self.assertEqual(seen, ["First one.", "Second one.", "Third one.", "Fourth one."])


class Documents(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def test_html(self):
        path = self.folder / "a.html"
        path.write_text("<title>x</title><h1>Hi</h1><script>no</script><p>a &amp;\n <b>b</b></p>")
        self.assertEqual(read_document(path), "Hi\n\na & b")

    def test_epub(self):
        path = self.folder / "a.epub"
        with zipfile.ZipFile(path, "w") as z:
            z.writestr("META-INF/container.xml", '<c xmlns="u"><rootfile full-path="O/p.opf"/></c>')
            z.writestr("O/p.opf", '<p xmlns="u"><manifest><item id="b" href="b%20.html"/>'
                       '<item id="a" href="a.html"/></manifest><spine><itemref idref="a"/>'
                       '<itemref idref="b"/></spine></p>')
            z.writestr("O/a.html", "<p>One</p>")
            z.writestr("O/b .html", "<p>Two</p>")
        self.assertEqual(read_document(path), "One\n\nTwo")

    def test_docx(self):
        path = self.folder / "a.docx"
        with zipfile.ZipFile(path, "w") as z:
            z.writestr("word/document.xml", '<d xmlns="u"><p><r><t>One </t></r><r><t>two</t></r>'
                       '</p><p><r><t>Three</t></r></p></d>')
        self.assertEqual(read_document(path), "One two\n\nThree")

    def test_bad_files_explain_themselves(self):
        for name, data in (("a.pdf", b"nope"), ("a.epub", b"nope"), ("a.txt", b""),
                           ("a.bin", b"\0\1")):
            (self.folder / name).write_bytes(data)
            with self.subTest(name), self.assertRaises(ValueError):
                read_document(self.folder / name)


if __name__ == "__main__":
    unittest.main()
