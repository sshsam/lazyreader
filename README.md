# Lazy Reader

Reads text and documents aloud. Free, fully offline, made for GNOME.

Written in Python with GTK 4 and libadwaita. No other frameworks, no pip packages.

## Run

    ./lazyreader.py                 # open the app
    ./lazyreader.py book.epub       # open a file and start reading
    ./lazyreader.py --clipboard     # read whatever you copied

`./install.sh` adds it to the app grid for your user; `./install.sh --remove` undoes that.

**Laziest setup:** after installing, open GNOME Settings → Keyboard → Custom Shortcuts and
bind a key to `~/.local/bin/lazyreader --clipboard` (write the path out in full, starting
with `/home/`). Then: copy, press the key, listen.

## Use

- Paste text, or open / drop a PDF, EPUB, DOCX, HTML, Markdown or text file.
- Reading starts at the cursor. Select some text to hear only that part.
- The menu can save the whole text as a WAV file.

| Shortcut | Action |
| --- | --- |
| Ctrl+Space | Play / pause |
| Esc | Stop |
| Alt+Left / Alt+Right | Previous / next sentence |
| Ctrl+Shift+V | Read the clipboard |
| Ctrl+O / Ctrl+S | Open document / save audio |

## Voices

- **Piper** ("lifelike"): by far the most human. Run `./get-voices.sh` once (about 350 MB);
  after that it works offline. For more English voices, choose from the
  [voice samples](https://rhasspy.github.io/piper-samples/) and pass the name, such as
  `./get-voices.sh en_GB-alba-medium`. Licences vary; see the voice's MODEL_CARD on Hugging Face.
  The New Zealand woman is speaker
  p335 of the [CSTR VCTK Corpus](https://datashare.ed.ac.uk/handle/10283/3443), CC BY 4.0.
  They are stored in `~/.local/share/lazyreader/piper`; delete that folder to remove them.
- **Flite** ("natural"): Sally and Robert, English only. No download needed, a step below Piper.

Lazy Reader only reads English.

## Requirements

Already present on a standard Ubuntu desktop. If something is missing:

    sudo apt install python3-gi gir1.2-adw-1 gir1.2-gstreamer-1.0 gstreamer1.0-plugins-base \
        gstreamer1.0-plugins-good libflite1 poppler-utils

## Code

- `lazyreader.py`: the window
- `get-voices.sh`: downloads Piper and its voices
- `speech.py`: voices, sentence splitting, playback
- `documents.py`: text from files
