# Download Manager

A small Windows app that uses Google Chrome to download files from supported download pages.

## Requirements

- Windows
- Python and the packages used by `gui.py`
- Google Chrome
- An internet connection

## How to use

1. Open `baslat.bat`.
2. Paste one download page URL per line into the links box. For FuckingFast, use the file's download page URL.
3. Set the number of concurrent downloads. Optionally enter the file size in MB; use `0` for automatic estimates.
4. Click **Save links**, then **Start downloads**.
5. Leave Chrome open while downloads are running. Files are saved in the `downloads` folder.

## Download button words

The app looks for a clickable button or link containing **Download** or **indir**. It also recognizes direct links ending in `.rar`, `.zip`, `.bin`, `.exe`, or `.iso`. If a page uses different wording or a different download flow, the app may not find the download button automatically.

Failed links are recorded in `downloads/failed_links.txt`.
