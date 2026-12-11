# FuckingFast Download Manager

A Windows desktop app designed primarily for downloading files from **FuckingFast** pages. It opens download pages in Google Chrome, looks for a download action, and tracks file progress.

> **FuckingFast-oriented:** The automation is tailored to FuckingFast-style download pages. Other sites may work if their pages expose a recognizable download button or direct file link, but they are not the main target.

## Search phrases

People looking for this project may search for:

- FuckingFast download manager for Windows
- Download files from FuckingFast automatically
- FuckingFast bulk download tool
- Windows app for FuckingFast links
- Chrome-based FuckingFast downloader

## Requirements

- Windows
- Python 3.10 or newer
- Google Chrome
- Internet connection
- Python packages listed in `requirements.txt`

Install the Python packages by double-clicking `download_requirements.bat`.

## Use

1. Run `baslat.bat`.
2. Paste one FuckingFast download page URL per line.
3. Set the maximum number of concurrent downloads. Enter a known file size in MB for a better progress estimate, or leave it at `0` for automatic estimates.
4. Click **Save links**, then **Start downloads**.
5. Keep Chrome open while the downloads run. Downloaded files are placed in the `downloads` folder beside the app.

The app looks for buttons or links containing **Download** or **indir**, and direct links ending in `.rar`, `.zip`, `.bin`, `.exe`, or `.iso`. Page changes or different download flows can prevent automatic detection. Failed links are logged to `downloads/failed_links.txt`.
