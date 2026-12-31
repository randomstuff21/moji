<img src="docs/icon.png" width="96" alt="Moji's icon: a black brush-painted 文 in front of a purple moon">

# Moji

Moji reads the text on your screen, in games, shows, manga and web pages.

- **Look up:** point at a Japanese word to see its reading and meaning.
- **Translate:** see Japanese, Chinese and Korean in your language, right on top of the original text.

It's free, and you don't need an account. **[Download Moji for Windows](https://github.com/randomstuff21/moji/releases/latest)**

Want to help test the next version? **[Try v0.3.0-beta.1](https://github.com/randomstuff21/moji/releases/tag/v0.3.0-beta.1)**. It translates games better, but it isn't finished: some labels don't look right yet.

Moji is a modified version of [meikipop](https://github.com/rtr46/meikipop) by rtr46, licensed under the GNU GPL v3 (see LICENSE). It adds translating, the bar on the screen, presets, a first-start guide, a Yomitan-style popup, Korean and Chinese, and more themes.

**Moji only supports Windows for now.** The Linux and macOS code from meikipop is still here, but Moji isn't tested on those systems.

## how it started

this video by meikipop's author shows looking up words:

https://github.com/user-attachments/assets/a1834197-3059-438c-a2dc-716e8ec9078f



## features

*   **works everywhere:** if you can see it on your screen, you can look it up. no more limitations of browser extensions, hooks or application-specific tools.
*   **ocr-powered:** reads japanese text directly from images, making it perfect for games, comics, and videos.
*   **blazingly fast:** the dictionary is pre-processed into a highly optimized format for instant lookups. the ui is designed to be lightweight and responsive.
*   **simple & intuitive:** just point your mouse and press a hotkey. that's it.
*   **highly customizable:** change the hotkey, theme, colors, and layout to create your perfect reading experience.
*   **region or fullscreen:** scan your entire screen or select a specific region (like a game window or manga page) to improve performance.
*   **pluggable ocr backend:** lets you choose whatever ocr suits you best. whether you want the highest accuracy remote ocr, that runs great even on low-end hardware or you want blazingly fast and private local ocr.

## philosophy & limitations

moji reads what is on your screen, and shows you what it means: one word at a time, or everything at once.

it is heavily inspired by the philosophy of [Nazeka](https://github.com/wareya/nazeka), a fantastic browser-based popup dictionary, and aims to bring that seamless experience to the entire desktop. it also draws inspiration from the ocr architecture of [owocr](https://github.com/AuroraWright/owocr/tree/master/owocr).

to maintain this focus, there are a few things moji is **not**:

*   **it is not an srs-mining tool.** moji does not include functionality to automatically create flashcards for programs like anki.
*   **it is not a multi-dictionary tool.** while moji lets you import yomitan dictionaries, it is designed to run best with a single, semi-custom jmdict+kanjidic dictionary. 

## installation

the first time moji starts, it downloads a dictionary and the files it needs to read your screen.

### easiest: the windows app

1. open the [newest release](https://github.com/randomstuff21/moji/releases/latest) and download **Moji.windows.x64.zip** under **Assets**. you don't need the other files.
2. right-click the zip, choose **Extract All**, and open the new folder.
3. double-click **Moji.exe**. if windows says "windows protected your pc", click **More info**, then **Run anyway**. it says that because moji isn't signed with a paid certificate.

a short guide opens the first time. `dictionary-...` on the releases page is the dictionary: moji downloads it by itself.

### run from source

this needs [git](https://git-scm.com/) and python 3.12. it also lets you change the program and add your own ocr providers.

```bash
git clone https://github.com/randomstuff21/moji.git
cd moji
python -m venv venv
venv\Scripts\activate
pip install -e .
moji  # run the application
```

### platform support

* **windows** - the only supported platform for now
* **linux and macos** - not supported. the code from the original meikipop is still included, but moji isn't tested there and may not work

the original meikipop's setup notes for unsupported platforms:
<details>
<summary>macos</summary>

* go to **System Preferences** > **Security & Privacy** > **Privacy**
* add/enable your terminal app in **Input Monitoring**, **Screen Recording** and **Accessibility**

note that there may be problems when using python 3.14. use one of [these workarounds](https://github.com/rtr46/meikipop/issues/43) if necessary.
</details>

<details>
<summary>wayland (alpha)</summary>

it is possible to run meikipop on wayland in principle, but depending on your specific setup you may need to take additional steps like installing additional dependencies, fixing some of the wayland specific code or changing some of your setup. since the wayland eco system is terribly fragmented and deliberately prevents apps like meikipop from working natively, don't expect any support, but feel free to open an issue regardless.

here are some tips and recommendations:
* consider switching to x11
* the easiest and most compatible way is trying to run the flatpak distribution of meikipop first, before trying any of the other tips 
* if the flatpak does not work for you, install via pypi or create an editable install and avoid the linux prebuilt, which only got tested on x11
* make sure you have xwayland working
* you may need to install additional python dependencies, depending on your system like `pip install pygobject`
* you may need to install additional os dependencies, depending on your distribution like:
  * fedora: `sudo dnf install libxcb xcb-util xcb-util-cursor libxkbcommon-x11 libxkbcommon xcb-util-wm xcb-util-keysyms pipewire-gstreamer`
  * ubuntu: `sudo apt install cmake libcairo2-dev libgirepository-2.0-dev libgstreamer1.0-dev gstreamer1.0-pipewire libxcb-xkb-dev libxcb-cursor-dev libxcb-xinerama0 libxkbcommon-x11-0 libxcb-cursor0 libxcb-icccm4 libxcb-keysyms1-dev libxcb-shape0`
* if meikipop is running, but doesn't show any popups, make sure to test lookups on a windowed xwayland application like steam
* ask your favorite llm for help
</details>

## how to use

1.  run the application (`moji`).
2.  it scans your main screen by default. to scan only part of it, right-click the tray icon and choose `Area for Looking Up` > `Region (Draw a Box)...`. you will be asked to draw the area again each time the app starts.
3.  move your mouse over any japanese text on your screen.
4.  a popup with dictionary entries will appear.
5.  use the **bar at the top of the screen** to switch between lookup and translate, choose the full screen, one window or a region, and pick the languages. point at a picture on it to see what it does. its arrow (or `ctrl+alt+b`) hides it to a small tab. to remove the bar completely, turn off `Show the Bar` in the settings.
6.  while translating, hold `right ctrl` to see the original text.
7.  **right-click moji's icon near the clock** to open the settings, change the text reader or quit.

## something doesn't work?

open the settings, go to `About` and click `Save Problem Report...`. it saves a file with moji's messages and settings, without your keys or any text from your screen. nothing is sent by itself: you can look into the file first, and then send it to the person who gave you moji.

## configuration

you can fully customize moji's behavior and appearance. right-click the tray icon and choose "settings" to open the configuration gui.

changes are saved to a platform-specific user data directory which contains `config.ini` and `dictionary.pkl`:
- windows: `%LOCALAPPDATA%\meikipop\`
- linux: `~/.config/meikipop/`
- macos: `~/Library/Application Support/meikipop/`

## what moji downloads and how to remove it

| download | when | from | size |
|---|---|---|---|
| dictionary | first start | [moji's github](https://github.com/randomstuff21/moji/releases) | about 14 mb (41 mb unpacked) |
| chrome screen ai (reads the text on your screen) | first start | google | about 77 mb (125 mb unpacked) on windows |
| meiki ocr | only if screen ai can't load, or you choose it | hugging face | |
| mida + VOCR6 | only if you choose it | hugging face | |
| offline translator | only if you choose it and click `Download` | github and hugging face | about 7.0 gb (best quality), 5.2 gb (balanced) or 3.3 gb (lightweight) |

the dictionary, screen ai and the offline translator are checked against known fingerprints (sha-256) before they are used.

*   **to free up space:** right-click the tray icon, open the settings and go to `Downloads`. tick what you don't need and click `Remove Selected...`. your settings and api keys are kept. the dictionary and the text reader you use are downloaded again when moji needs them.
*   **to uninstall:** in the same place, click `Remove Everything...`. this also deletes your settings, api keys and imported dictionaries. then delete moji itself.
*   **to get a newer dictionary:** update moji, remove `Dictionary` under `Downloads` and start moji again. this also replaces dictionaries you imported.

the dictionary contains data from these projects:
*   [JMdict](https://www.edrdg.org/wiki/index.php/JMdict-EDICT_Dictionary_Project) and [KANJIDIC2](https://www.edrdg.org/wiki/index.php/KANJIDIC_Project), property of the [Electronic Dictionary Research and Development Group](https://www.edrdg.org/), used in conformance with the group's [licence](https://www.edrdg.org/edrdg/licence.html) ([CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/))
*   [jiten.moe](https://jiten.moe/other) word frequencies ([CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/))
*   [CHISE](https://github.com/chise/ids) kanji components, via [cjkvi-ids](https://github.com/cjkvi/cjkvi-ids) ([GPL v2 or later](https://www.gnu.org/licenses/old-licenses/gpl-2.0.html))
*   word ending rules from [Nazeka](https://github.com/wareya/nazeka) (public domain)

## using alternative ocr backends...

moji's architecture allows you to choose whatever ocr suits your use case best:
- chrome screen ai (default/local): most accurate local ocr. downloads its files from google on first use (about 77 mb on windows). if that fails, meikiocr is used until the next start.
- meikiocr (local): ~~possibly the fastest local~~ ocr worth using on cpu and can run even faster on nvidia gpus. primarily designed for video games with horizontal text. poor accuracy for vertical text.
- mida + VOCR6 (local): experimental ocr pipeline that is >3x faster than meikiocr at nearly the same accuracy. supports
  vertical text.
- google lens (remote): high accuracy, but requires an internet connection and has higher latency then the local options.
- owocr: owocr lets you choose from even more ocr backends (see below)
- custom ocr provider: if you are running from source it is very simple to integrate any ocr provider on your own (see below) 

### ...via owocr provider

owocr lets you run any relevant ocr engine and lets moji use it. just run a local [owocr](https://github.com/AuroraWright/owocr/tree/master/owocr) instance and select the owocr ocr provider from moji's system tray menu.

make sure you:

* use owocr 1.15.0 or newer
* enable reading from and writing to websockets
* choose the json output format
* and use an ocr backend that supports coordinates (most do)
    ```bash
    pip install -U "owocr>=1.15"
    owocr -r websocket -w websocket -of json -e glens # replace glens with your favorite owocr backend
    ```

### ...via custom ocr provider

you can develop your own ocr provider. to get started, you can copy the `dummy` provider and use it as a template.

for a complete guide, see: [how to create a custom ocr provider](docs/CUSTOM_OCR_PROVIDER.md)

## building your own dictionary (optional)

in case you want to update your dictionary you can simply run:

```bash
moji build-dict
```

if you want to import a yomitan dictionary that is possible as well. you can import multiple yomitan dictionaries at once, but be aware that this will overwrite your default dictionary:

```bash
# try to keep as much of the dictionary's original formatting
moji import-yomitan-dict-html my_yomitan_dict.zip
# or create a compact, text only dictionary
moji import-yomitan-dict-text my_yomitan_dict.zip
# or import multiple dictionaries at once
moji import-yomitan-dict-text dict1.zip dict2.zip
```

## license

moji is based on [meikipop](https://github.com/rtr46/meikipop) by rtr46 and is licensed under the GNU General Public License v3.0. see the `LICENSE` file for the full license text.


