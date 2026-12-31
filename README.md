# Lazy Reader

Reads English text and documents aloud. Free, private, and offline after a one-time voice
download. Made for GNOME.

Written in Python with GTK 4 and libadwaita. No other frameworks, no pip packages.

## Install

1. Install what it needs (Ubuntu package names):

       sudo apt install git curl python3-gi gir1.2-adw-1 gir1.2-gstreamer-1.0 \
           gstreamer1.0-plugins-base gstreamer1.0-plugins-good libflite1 poppler-utils

2. Get Lazy Reader:

       git clone https://github.com/sshsam/lazyreader
       cd lazyreader

3. Download the lifelike voices (about 350 MB, only needed once):

       sh get-voices.sh

4. Add it to the app grid, for your user only:

       sh install.sh

To uninstall, run `sh install.sh --remove`. Downloaded voices are kept in
`~/.local/share/lazyreader/piper`; delete that folder to remove them too.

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

**Laziest setup:** open GNOME Settings → Keyboard → Custom Shortcuts and bind a key to
`~/.local/bin/lazyreader --clipboard` (write the path out in full, starting with `/home/`).
Then: copy, press the key, listen.

To run it without installing:

    python3 lazyreader.py                 # open the app
    python3 lazyreader.py book.epub       # open a file and start reading
    python3 lazyreader.py --clipboard     # read whatever you copied

## Voices

- **Lifelike** ([Piper](https://github.com/rhasspy/piper)): John, Kristin, Cori and a woman from
  New Zealand. For more English voices, choose from the
  [samples](https://rhasspy.github.io/piper-samples/) and pass the name, such as
  `sh get-voices.sh en_GB-alba-medium`.
- **Natural** ([Flite](https://github.com/festvox/flite)): Sally and Robert. No download needed,
  but a step below Piper.

## Code

- `lazyreader.py`: the window
- `speech.py`: voices, sentence splitting, playback
- `documents.py`: text from files
- `get-voices.sh`: downloads Piper and its voices
- `test_lazyreader.py`: tests, run with `python3 -m unittest`

## Licence

Lazy Reader is under the [MIT licence](LICENSE). The speech engines and voices are separate
projects with their own licences; for a Piper voice, see its MODEL_CARD on
[Hugging Face](https://huggingface.co/rhasspy/piper-voices). The New Zealand woman is speaker
p335 of the [CSTR VCTK Corpus](https://datashare.ed.ac.uk/handle/10283/3443), CC BY 4.0.
