#!/usr/bin/python3
"""Lazy Reader: an offline text-to-speech app for GNOME."""

import json
import sys
import threading
import wave
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk

from documents import PATTERNS, read_document
from speech import Reader, Synthesizer, split_sentences

APP_ID = "io.github.sshsam.LazyReader"
SETTINGS = Path(GLib.get_user_config_dir()) / "lazyreader" / "settings.json"
SHORTCUTS = [
    ("Play or pause", "play", ["<Control>space"]),
    ("Stop", "stop", ["Escape"]),
    ("Previous sentence", "previous", ["<Alt>Left"]),
    ("Next sentence", "next", ["<Alt>Right"]),
    ("Read the clipboard", "clipboard", ["<Control><Shift>v"]),
    ("Open a document", "open", ["<Control>o"]),
    ("Save as audio", "export", ["<Control>s"]),
    ("Keyboard shortcuts", "shortcuts", ["<Control>question"]),
]


def load_settings():
    try:
        settings = json.loads(SETTINGS.read_text())
        return settings if isinstance(settings, dict) else {}
    except (OSError, ValueError):
        return {}


def button(icon, tooltip, action, *classes):
    widget = Gtk.Button(icon_name=icon, tooltip_text=tooltip, action_name=f"win.{action}",
                        valign=Gtk.Align.CENTER)
    for name in classes:
        widget.add_css_class(name)
    return widget


class Window(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="Lazy Reader",
                         default_width=760, default_height=680)
        self.set_size_request(360, 320)
        self.settings = load_settings()
        self.synthesizer = Synthesizer()
        self.voices = self._sorted_voices()
        self.reader = Reader(self.synthesizer, self._show_sentence, self._show_state,
                             self.toast)
        self.speed_timer = 0
        self.exporting = False
        self.loading = 0
        self.name = "speech"

        handlers = {
            "play": self._play, "stop": self.reader.stop,
            "previous": lambda: self.reader.skip(-1), "next": lambda: self.reader.skip(1),
            "clipboard": self.read_clipboard, "open": self._choose_file,
            "export": self._choose_export, "shortcuts": self._show_shortcuts,
            "about": self._show_about,
        }
        for name, handler in handlers.items():
            action = Gio.SimpleAction.new(name, None)
            action.connect("activate", lambda *_, run=handler: run())
            self.add_action(action)
        for _, name, keys in SHORTCUTS:
            app.set_accels_for_action(f"win.{name}", keys)

        self._build()
        self._show_state("stopped")
        self._apply_voice()
        self.connect("close-request", self._on_close)
        if not self.voices:
            self.toast("No voices found. Install libflite1 or run get-voices.sh")

    # ---------------------------------------------------------------- Layout

    def _build(self):
        header = Adw.HeaderBar()
        header.pack_start(button("document-open-symbolic", "Open a document (Ctrl+O)", "open"))
        header.pack_start(button("edit-paste-symbolic",
                                 "Read the clipboard (Ctrl+Shift+V)", "clipboard"))
        menu = Gio.Menu()
        menu.append("Save as Audio…", "win.export")
        menu.append("Keyboard Shortcuts", "win.shortcuts")
        menu.append("About Lazy Reader", "win.about")
        header.pack_end(Gtk.MenuButton(icon_name="open-menu-symbolic", menu_model=menu,
                                       primary=True, tooltip_text="Main menu"))

        self.view = Gtk.TextView(
            wrap_mode=Gtk.WrapMode.WORD_CHAR, top_margin=24, bottom_margin=24,
            left_margin=24, right_margin=24, pixels_inside_wrap=5, pixels_below_lines=5)
        self.view.add_css_class("reading")
        self.view.update_property([Gtk.AccessibleProperty.LABEL], ["Text to read"])
        self.buffer = self.view.get_buffer()
        self.sentence_tag = self.buffer.create_tag("sentence", background="rgba(255,190,0,0.22)")

        hint = Adw.StatusPage(
            icon_name="audio-speakers-symbolic", title="Too Lazy to Read?",
            description="Type or paste text here, or drop a document.\n"
                        "PDF, EPUB, Word, HTML and plain text all work.",
            can_target=False)
        self.buffer.connect("changed", lambda b: hint.set_visible(b.get_char_count() == 0))

        scroller = Gtk.ScrolledWindow(vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER,
                                      child=Adw.ClampScrollable(maximum_size=760, child=self.view))
        overlay = Gtk.Overlay(child=scroller)
        overlay.add_overlay(hint)
        drop = Gtk.DropTarget.new(Gdk.FileList, Gdk.DragAction.COPY)
        drop.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        drop.connect("drop", self._on_drop)
        overlay.add_controller(drop)
        self.toasts = Adw.ToastOverlay(child=overlay)

        toolbar = Adw.ToolbarView(content=self.toasts)
        toolbar.add_top_bar(header)
        toolbar.add_bottom_bar(self._build_controls())
        self.set_content(toolbar)

        css = Gtk.CssProvider()
        css.load_from_string("textview.reading { font-size: 1.15em; background: none; }")
        Gtk.StyleContext.add_provider_for_display(
            self.get_display(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

    def _build_controls(self):
        names = Gtk.StringList.new([v.name for v in self.voices])
        self.voice_menu = Gtk.DropDown(
            model=names, enable_search=True, tooltip_text="Voice", valign=Gtk.Align.CENTER,
            expression=Gtk.PropertyExpression.new(Gtk.StringObject, None, "string"),
            search_match_mode=Gtk.StringFilterMatchMode.SUBSTRING)
        self.voice_menu.set_size_request(150, -1)
        saved = self.settings.get("voice")
        for i, voice in enumerate(self.voices):
            if voice.id == saved:
                self.voice_menu.set_selected(i)
        self.voice_menu.connect("notify::selected", lambda *_: self._apply_voice())

        self.play_button = button("media-playback-start-symbolic", "Play", "play",
                                  "circular", "suggested-action")
        self.play_button.set_size_request(48, 48)
        transport = Gtk.Box(spacing=6, halign=Gtk.Align.CENTER)
        transport.append(button("media-skip-backward-symbolic", "Previous sentence",
                                "previous", "circular", "flat"))
        transport.append(self.play_button)
        transport.append(button("media-skip-forward-symbolic", "Next sentence",
                                "next", "circular", "flat"))
        transport.append(button("media-playback-stop-symbolic", "Stop",
                                "stop", "circular", "flat"))

        try:
            speed = min(3.0, max(0.5, float(self.settings.get("speed", 1.0))))
        except (TypeError, ValueError):
            speed = 1.0
        self.speed = Gtk.SpinButton.new_with_range(0.5, 3.0, 0.1)
        self.speed.set_value(speed)
        self.speed.set_valign(Gtk.Align.CENTER)
        self.speed.set_tooltip_text("Speed")
        self.speed.connect("value-changed", self._on_speed)

        row = Gtk.CenterBox(margin_top=8, margin_bottom=8, margin_start=12, margin_end=12,
                            start_widget=self.voice_menu, center_widget=transport,
                            end_widget=self.speed)
        # On narrow windows, stack the controls.
        narrow = Adw.Breakpoint.new(Adw.BreakpointCondition.parse("max-width: 620sp"))
        narrow.add_setter(row, "orientation", Gtk.Orientation.VERTICAL)
        narrow.add_setter(self.voice_menu, "margin-bottom", 6)
        narrow.add_setter(self.speed, "margin-top", 6)
        self.add_breakpoint(narrow)
        return row

    def _sorted_voices(self):
        """Voices for the desktop's language first, best engine first."""
        locale = (GLib.get_language_names()[0].split(".")[0]).replace("_", "-").lower()
        language = locale.split("-")[0]

        def rank(voice):
            code = voice.language.lower()
            matches = 0 if code == locale else 1 if code.split("-")[0] == language else 2
            engine = ["piper", "flite"].index(voice.id.split(":")[0])
            return (matches == 2, engine, matches)

        return sorted(self.synthesizer.voices, key=rank)

    # -------------------------------------------------------------- Settings

    def _voice(self):
        selected = self.voice_menu.get_selected()
        return self.voices[selected].id if selected < len(self.voices) else None

    def _apply_voice(self):
        if self._voice():
            self.reader.configure(self._voice(), round(self.speed.get_value(), 1))

    def _on_speed(self, _):
        # Wait until the user has finished clicking before restarting the sentence.
        if self.speed_timer:
            GLib.source_remove(self.speed_timer)

        def apply():
            self.speed_timer = 0
            self._apply_voice()

        self.speed_timer = GLib.timeout_add(300, apply)

    def _on_close(self, _):
        self.reader.stop()
        try:
            SETTINGS.parent.mkdir(parents=True, exist_ok=True)
            SETTINGS.write_text(json.dumps(
                {"voice": self._voice(), "speed": round(self.speed.get_value(), 1)}))
        except OSError as error:
            print(f"lazyreader: could not save settings: {error}")
        return False

    # --------------------------------------------------------------- Reading

    def _text(self):
        # include_hidden_chars=True keeps offsets equal to buffer offsets.
        return self.buffer.get_text(*self.buffer.get_bounds(), True)

    def _play(self):
        if self.reader.state != "stopped":
            self.reader.toggle_pause()
            return
        if not self._voice():
            return
        text, first = self._text(), 0
        selection = self.buffer.get_selection_bounds()
        if selection:
            start, end = (i.get_offset() for i in selection)
            spans = [(a + start, b + start) for a, b in split_sentences(text[start:end])]
        else:
            spans = split_sentences(text)
            cursor = self.buffer.get_iter_at_mark(self.buffer.get_insert()).get_offset()
            # Start at the cursor, or from the top if nothing comes after it.
            first = next((i for i, (_, end) in enumerate(spans) if end > cursor), 0)
        if not spans:
            self.toast("There is nothing to read yet")
            return
        self.reader.start(text, spans, first)

    def read_text(self, text, name="speech"):
        self.reader.stop()
        self.name = name
        self.buffer.set_text(text)
        self.buffer.place_cursor(self.buffer.get_start_iter())
        self._play()

    def read_clipboard(self):
        def done(clipboard, result):
            try:
                text = clipboard.read_text_finish(result)
            except GLib.Error:
                text = None
            if text and text.strip():
                self.read_text(text.replace("\r\n", "\n").replace("\0", ""))
            else:
                self.toast("There is no text on the clipboard")

        self.get_clipboard().read_text_async(None, done)

    def read_clipboard_when_focused(self):
        """Wayland only shares the clipboard with the focused window."""
        if self.is_active():
            self.read_clipboard()
            return

        def focused(*_):
            if self.is_active():
                self.disconnect(handler)
                self.read_clipboard()

        handler = self.connect("notify::is-active", focused)

    def _show_state(self, state):
        active = state != "stopped"
        for name in ("previous", "next", "stop"):
            self.lookup_action(name).set_enabled(active)
        # Editing would move the text away from the offsets being read.
        self.view.set_editable(not active)
        self.view.set_cursor_visible(not active)
        playing = state == "playing"
        self.play_button.set_icon_name(
            "media-playback-pause-symbolic" if playing else "media-playback-start-symbolic")
        self.play_button.set_tooltip_text("Pause" if playing else "Play")
        if not active:
            self._highlight()

    def _highlight(self, start=0, end=0):
        self.buffer.remove_tag(self.sentence_tag, *self.buffer.get_bounds())
        if end > start:
            self.buffer.apply_tag(self.sentence_tag, self.buffer.get_iter_at_offset(start),
                                  self.buffer.get_iter_at_offset(end))

    def _show_sentence(self, start, end):
        self._highlight(start, end)
        # Leave the cursor here, so Play resumes from this sentence after Stop.
        self.buffer.place_cursor(self.buffer.get_iter_at_offset(start))
        self.view.scroll_to_mark(self.buffer.get_insert(), 0.2, False, 0, 0)

    # ----------------------------------------------------------------- Files

    def open_file(self, file):
        path = file.get_path()
        if not path:
            self.toast("Only files on this computer can be opened")
            return
        self.loading += 1
        ticket = self.loading  # only the most recently opened file wins

        def finish(text, error):
            if ticket == self.loading:
                self.toast(error) if error else self.read_text(text, Path(path).stem)

        def work():
            try:
                text, error = read_document(path), None
            except ValueError as problem:
                text, error = None, str(problem)
            GLib.idle_add(finish, text, error)

        threading.Thread(target=work, daemon=True).start()

    def _choose_file(self):
        documents = Gtk.FileFilter(name="Documents")
        for pattern in PATTERNS:
            documents.add_suffix(pattern[2:])
        everything = Gtk.FileFilter(name="All files")
        everything.add_pattern("*")
        filters = Gio.ListStore.new(Gtk.FileFilter)
        filters.append(documents)
        filters.append(everything)

        def done(dialog, result):
            try:
                self.open_file(dialog.open_finish(result))
            except GLib.Error:
                pass  # cancelled

        Gtk.FileDialog(title="Open a Document", filters=filters).open(self, None, done)

    def _on_drop(self, _, files, *__):
        files = files.get_files()
        if files:
            self.open_file(files[0])
        return bool(files)

    # ---------------------------------------------------------------- Export

    def _choose_export(self):
        if self.exporting:
            self.toast("Already saving. Please wait")
            return
        text = self._text()
        spans = split_sentences(text)
        if not spans or not self._voice():
            self.toast("There is nothing to save yet")
            return

        def done(dialog, result):
            try:
                path = dialog.save_finish(result).get_path()
            except GLib.Error:
                return  # cancelled
            if path:
                self.export(path, text, spans)
            else:
                self.toast("Choose a folder on this computer")

        Gtk.FileDialog(title="Save as Audio", initial_name=f"{self.name}.wav").save(
            self, None, done)

    def export(self, path, text, spans):
        voice, speed = self._voice(), round(self.speed.get_value(), 1)
        self.exporting = True
        progress = self.toast("Saving audio…", timeout=0)

        def finish(message):
            self.exporting = False
            progress.dismiss()
            self.toast(message)

        def work():
            try:
                with wave.open(path, "wb") as audio:
                    for i, (start, end) in enumerate(spans):
                        clip = self.synthesizer.synthesize(text[start:end], voice, speed)
                        if i == 0:
                            audio.setnchannels(1)
                            audio.setsampwidth(2)
                            audio.setframerate(clip.rate)
                        audio.writeframes(clip.pcm)
                message = f"Saved {Path(path).name}"
            except Exception as error:  # always report back, or saving stays locked
                message = f"Could not save: {error}"
            GLib.idle_add(finish, message)

        threading.Thread(target=work, daemon=True).start()

    # --------------------------------------------------------------- Dialogs

    def toast(self, message, timeout=4):
        toast = Adw.Toast(title=message, use_markup=False, timeout=timeout)
        self.toasts.add_toast(toast)
        return toast

    def _show_shortcuts(self):
        group = Adw.PreferencesGroup()
        for title, _, keys in SHORTCUTS:
            row = Adw.ActionRow(title=title)
            _, key, modifiers = Gtk.accelerator_parse(keys[0])
            row.add_suffix(Gtk.Label(label=Gtk.accelerator_get_label(key, modifiers),
                                     css_classes=["dim-label"]))
            group.add(row)
        page = Adw.PreferencesPage()
        page.add(group)
        view = Adw.ToolbarView(content=page)
        view.add_top_bar(Adw.HeaderBar())
        Adw.Dialog(title="Keyboard Shortcuts", child=view, content_width=420,
                   content_height=520).present(self)

    def _show_about(self):
        Adw.AboutDialog(application_name="Lazy Reader", application_icon=APP_ID, version="1.0",
                        website="https://github.com/sshsam/lazyreader",
                        license_type=Gtk.License.MIT_X11,
                        comments="Reads text aloud. Free, offline and private.").present(self)


class App(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE)
        self.add_main_option("clipboard", ord("c"), GLib.OptionFlags.NONE,
                             GLib.OptionArg.NONE, "Read the clipboard aloud", None)

    def do_activate(self):
        (self.props.active_window or Window(self)).present()

    def do_command_line(self, command_line):
        self.activate()
        window = self.props.active_window
        files = command_line.get_arguments()[1:]
        if command_line.get_options_dict().contains("clipboard"):
            window.read_clipboard_when_focused()
        elif files:
            window.open_file(command_line.create_file_for_arg(files[0]))
        return 0


if __name__ == "__main__":
    GLib.set_prgname(APP_ID)
    GLib.set_application_name("Lazy Reader")
    sys.exit(App().run(sys.argv))
