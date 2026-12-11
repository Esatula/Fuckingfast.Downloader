import os
import subprocess
import re
import urllib.parse
import time
import glob
from datetime import datetime
import threading

import customtkinter as ctk
import undetected_chromedriver as uc
from selenium.webdriver.common.by import By

# Windows'ta Python kapanırken uc.Chrome.__del__ içindeki time.sleep()
# WinError 6 (invalid handle) fırlatıyor. Bunu en baştan devre dışı bırak.
try:
    _original_del = uc.Chrome.__del__
    def _safe_del(self):
        try:
            _original_del(self)
        except OSError:
            pass
    uc.Chrome.__del__ = _safe_del
except Exception:
    pass

# ── AYARLAR ────────────────────────────────────────────────────────────────
DEFAULT_MAX_CONCURRENT = 3
SPEED_HISTORY_LEN      = 8
# FIX: Mutlak yol — script nerede çalıştırılırsa çalıştırılsın links.txt bulunur
BASE_DIR               = os.path.dirname(os.path.abspath(__file__))
# ───────────────────────────────────────────────────────────────────────────

ctk.set_appearance_mode("Dark")
ctk.set_default_color_theme("blue")

def get_chrome_version() -> int | None:
    """Windows registry'den yüklü Chrome major versiyonunu oku."""
    try:
        result = subprocess.run(
            ['reg', 'query', r'HKEY_CURRENT_USER\Software\Google\Chrome\BLBeacon', '/v', 'version'],
            capture_output=True, text=True
        )
        match = re.search(r'(\d+)\.', result.stdout)
        if match:
            return int(match.group(1))
    except Exception:
        pass
    return None

def get_filename_from_url(url: str) -> str:
    if '#' in url:
        return urllib.parse.unquote(url.split('#')[-1])
    parsed = urllib.parse.urlparse(url)
    name = os.path.basename(parsed.path)
    return urllib.parse.unquote(name) if name else 'downloaded_file'

def is_download_complete(download_dir: str, filename: str) -> bool:
    filepath   = os.path.join(download_dir, filename)
    crdownload = filepath + ".crdownload"
    return os.path.exists(filepath) and not os.path.exists(crdownload)

class DownloadTask:
    def __init__(self, url: str, download_dir: str):
        self.url          = url
        self.download_dir = download_dir
        self.state        = 'PENDING'
        self.handle       = None
        self.crd_path     = None
        # FIX: snapshot → crd_snapshot (sadece .crdownload'lar)
        self.crd_snapshot      = set()
        # FIX: Unconfirmed tamamlanma tespiti için tam dosya snapshot'ı
        self.complete_snapshot = set()
        self.timer        = 0
        self.ui_frame     = None
        self.filename     = get_filename_from_url(url)

        self.crd_gone_count = 0
        self.prev_mb        = 0.0
        self.prev_time      = 0.0
        self.speed_history  = []
        self.peak_mb        = 0.0
        self.est_size_mb    = 0.0
        self.stall_time     = 0

class DownloadTaskFrame(ctk.CTkFrame):
    def __init__(self, master, filename, **kwargs):
        super().__init__(master, **kwargs)
        self.filename = filename

        self.grid_columnconfigure(1, weight=1)

        # FIX: width 150→200, truncate 30→40 karakter
        self.lbl_name = ctk.CTkLabel(self, text=filename[:40], width=200, anchor="w", font=ctk.CTkFont(weight="bold"))
        self.lbl_name.grid(row=0, column=0, padx=10, pady=5)

        self.progressbar = ctk.CTkProgressBar(self)
        self.progressbar.grid(row=0, column=1, padx=10, pady=5, sticky="ew")
        self.progressbar.set(0)

        self.lbl_status = ctk.CTkLabel(self, text="Queued", width=220, anchor="e")
        self.lbl_status.grid(row=0, column=2, padx=10, pady=5)

    def update_status(self, progress_val: float, status_text: str):
        self.progressbar.set(progress_val)
        self.lbl_status.configure(text=status_text)


class App(ctk.CTk):
    def __init__(self):
        super().__init__()

        self.title("Download Manager (Safe V3)")
        self.geometry("950x700")
        # FIX: Pencere kapatma koruması
        self.protocol("WM_DELETE_WINDOW", self._on_closing)
        self._driver = None

        # Ekran boyutunu kaydet (Chrome pencere boyutu hesabı için)
        self.update_idletasks()  # tkinter'ın ekran bilgisini hazırlaması için
        self._screen_w = self.winfo_screenwidth()
        self._screen_h = self.winfo_screenheight()
        
        # Sütun yapısı
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)
        
        # Sol Menü (Ayarlar)
        self.sidebar_frame = ctk.CTkFrame(self, width=200, corner_radius=0)
        self.sidebar_frame.grid(row=0, column=0, rowspan=4, sticky="nsew")
        self.sidebar_frame.grid_rowconfigure(5, weight=1)
        
        self.logo_label = ctk.CTkLabel(self.sidebar_frame, text="⚙️ Settings", font=ctk.CTkFont(size=20, weight="bold"))
        self.logo_label.grid(row=0, column=0, padx=20, pady=(20, 20))
        
        # Ayar: Eşzamanlı
        self.lbl_conc = ctk.CTkLabel(self.sidebar_frame, text="Concurrent downloads:")
        self.lbl_conc.grid(row=1, column=0, padx=20, pady=(10,0), sticky="w")
        self.entry_conc = ctk.CTkEntry(self.sidebar_frame)
        self.entry_conc.insert(0, str(DEFAULT_MAX_CONCURRENT))
        self.entry_conc.grid(row=2, column=0, padx=20, pady=(0, 20), sticky="ew")
        
        # Ayar: Dosya Boyutu (MB)
        self.lbl_size = ctk.CTkLabel(self.sidebar_frame, text="File size in MB (0 = auto):")
        self.lbl_size.grid(row=3, column=0, padx=20, pady=(10,0), sticky="w")
        self.entry_size = ctk.CTkEntry(self.sidebar_frame)
        self.entry_size.insert(0, "0")
        self.entry_size.grid(row=4, column=0, padx=20, pady=(0, 20), sticky="ew")
        
        # Sağ İçerik
        self.main_frame = ctk.CTkFrame(self)
        self.main_frame.grid(row=0, column=1, padx=10, pady=10, sticky="nsew")
        self.main_frame.grid_rowconfigure(1, weight=1)
        self.main_frame.grid_rowconfigure(4, weight=2)  # FIX: downloads_scroll genişlesin
        self.main_frame.grid_columnconfigure(0, weight=1)
        
        # Linkler Textbox
        self.lbl_links = ctk.CTkLabel(self.main_frame, text="Download links (one URL per line):", font=ctk.CTkFont(weight="bold"))
        self.lbl_links.grid(row=0, column=0, padx=10, pady=(10, 0), sticky="w")
        
        self.textbox_links = ctk.CTkTextbox(self.main_frame, height=120)
        self.textbox_links.grid(row=1, column=0, padx=10, pady=(5, 10), sticky="nsew")
        self.load_links()
        
        # Butonlar
        self.btn_frame = ctk.CTkFrame(self.main_frame, fg_color="transparent")
        self.btn_frame.grid(row=2, column=0, padx=10, pady=5, sticky="ew")
        
        self.btn_save = ctk.CTkButton(self.btn_frame, text="💾 Save links", command=self.save_links)
        self.btn_save.pack(side="left", padx=5)

        self.btn_info = ctk.CTkButton(self.btn_frame, text="ℹ Info", width=90, command=self.show_guide)
        self.btn_info.pack(side="left", padx=5)
        
        self.btn_start = ctk.CTkButton(self.btn_frame, text="▶️ Start downloads", fg_color="green", hover_color="darkgreen", command=self.start_download_thread)
        self.btn_start.pack(side="right", padx=5)
        
        # İndirmeler Listesi
        self.lbl_down = ctk.CTkLabel(self.main_frame, text="Active downloads:", font=ctk.CTkFont(weight="bold"))
        self.lbl_down.grid(row=3, column=0, padx=10, pady=(10, 0), sticky="w")
        
        self.downloads_scroll = ctk.CTkScrollableFrame(self.main_frame, height=250)
        self.downloads_scroll.grid(row=4, column=0, padx=10, pady=(5, 10), sticky="nsew")
        
        # Global Progress
        self.global_frame = ctk.CTkFrame(self.main_frame)
        self.global_frame.grid(row=5, column=0, padx=10, pady=10, sticky="ew")
        
        self.lbl_global_stat = ctk.CTkLabel(self.global_frame, text="Ready", font=ctk.CTkFont(weight="bold"))
        self.lbl_global_stat.pack(padx=10, pady=(5,0), anchor="w")
        
        self.global_progress = ctk.CTkProgressBar(self.global_frame)
        self.global_progress.pack(fill="x", padx=10, pady=10)
        self.global_progress.set(0)
        
        self.is_downloading = False

    def show_guide(self):
        guide = ctk.CTkToplevel(self)
        guide.title("Download Manager — User Guide")
        guide.geometry("560x480")
        guide.transient(self)
        guide.grab_set()

        heading = ctk.CTkLabel(guide, text="How to use the download manager", font=ctk.CTkFont(size=18, weight="bold"))
        heading.pack(anchor="w", padx=20, pady=(20, 10))
        body = ctk.CTkTextbox(guide, wrap="word")
        body.pack(fill="both", expand=True, padx=20, pady=(0, 15))
        body.insert("1.0", """1. Add links
Paste one download page URL on each line in the links box. Links are saved in links.txt next to this application.

2. Choose settings
Concurrent downloads controls how many files are processed at once. The default is 3. Set File size in MB to a known total size to improve progress estimates; leave it at 0 to estimate automatically.

3. Save and start
Click Save links to save your list, then click Start downloads. The app opens Chrome and handles the download pages. Keep the browser window open while downloads are running.

4. Find downloaded files
Files are saved in the downloads folder beside this application. Existing completed files are skipped when you start again. Failed links are recorded in downloads/failed_links.txt.

Requirements
Python and the required Python packages, plus Google Chrome, must be installed. An internet connection is required. The app uses Chrome to access the links.

Notes
Progress and remaining-time values are estimates unless you enter the known file size. Closing the app during a download stops the active downloads.""")
        body.configure(state="disabled")
        ctk.CTkButton(guide, text="Close", command=guide.destroy).pack(pady=(0, 15))

    # ── Pencere Kapatma Koruması ──────────────────────────────────────────
    def _on_closing(self):
        if self.is_downloading:
            import tkinter.messagebox as mb
            if not mb.askyesno(
                "Confirm exit",
                "A download is in progress.\nChrome will close and downloads will stop.\nDo you want to exit anyway?"
            ):
                return
        if self._driver:
            try:
                self._driver.quit()
            except Exception:
                pass
        self.destroy()

    # FIX: Mutlak yol ile links.txt yükle
    def load_links(self):
        links_path = os.path.join(BASE_DIR, "links.txt")
        if os.path.exists(links_path):
            with open(links_path, "r", encoding="utf-8") as f:
                self.textbox_links.insert("1.0", f.read())

    def save_links(self):
        text = self.textbox_links.get("1.0", "end-1c")
        links_path = os.path.join(BASE_DIR, "links.txt")
        with open(links_path, "w", encoding="utf-8") as f:
            f.write(text)
        self.lbl_global_stat.configure(text="Links saved to links.txt")

    # FIX: Thread-safe log — self.after() ile ana thread'e yönlendir
    def log(self, msg: str):
        self.after(0, lambda: self.lbl_global_stat.configure(text=msg))

    def _set_progress(self, val: float):
        self.after(0, lambda: self.global_progress.set(val))

    def _ui_task_status(self, task, prog: float, text: str):
        self.after(0, lambda: task.ui_frame.update_status(prog, text))

    def _ui_task_name(self, task, name: str):
        self.after(0, lambda: task.ui_frame.lbl_name.configure(text=name[:40]))
        
    def start_download_thread(self):
        if self.is_downloading:
            return
            
        self.save_links()
        
        try:
            self.max_conc = int(self.entry_conc.get())
        except:
            self.max_conc = DEFAULT_MAX_CONCURRENT
            
        try:
            self.total_mb = float(self.entry_size.get())
        except:
            self.total_mb = 0.0
            
        self.is_downloading = True
        self.btn_start.configure(state="disabled", text="Downloading...")
        
        # Temizle
        for widget in self.downloads_scroll.winfo_children():
            widget.destroy()
        
        threading.Thread(target=self.download_process, daemon=True).start()

    def _finish(self):
        """İndirme bitince UI'yı sıfırla (thread-safe)."""
        self.is_downloading = False
        self.after(0, lambda: self.btn_start.configure(state="normal", text="▶️ Start downloads"))

    def download_process(self):
        links_path = os.path.join(BASE_DIR, "links.txt")
        if not os.path.exists(links_path):
            self.log("links.txt was not found")
            self._finish()
            return

        with open(links_path, 'r', encoding='utf-8') as f:
            all_urls = [line.strip() for line in f if line.strip()]

        if not all_urls:
            self.log("links.txt is empty")
            self._finish()
            return

        download_dir = os.path.join(BASE_DIR, "downloads")
        os.makedirs(download_dir, exist_ok=True)

        # FIX: Başlangıçta TÜM eski .crdownload dosyalarını temizle
        # (Unconfirmed dahil — eski yöntem bunları atlıyordu)
        for stale in glob.glob(os.path.join(download_dir, "*.crdownload")):
            try:
                os.remove(stale)
            except Exception:
                pass

        pending_urls    = []
        completed_count = 0
        for u in all_urls:
            if is_download_complete(download_dir, get_filename_from_url(u)):
                completed_count += 1
            else:
                pending_urls.append(u)

        total_files = len(all_urls)
        self.log(f"Total: {total_files} | Pending: {len(pending_urls)} | Already downloaded: {completed_count}")
        self._set_progress(completed_count / max(1, total_files))

        if not pending_urls:
            self.log("✔ All files have already been downloaded")
            self._finish()
            return

        options = uc.ChromeOptions()
        prefs = {
            "download.default_directory": download_dir,
            "download.prompt_for_download": False,
            "download.directory_upgrade": True,
            "safebrowsing.enabled": True,
            "profile.default_content_setting_values.automatic_downloads": 1,
        }
        options.add_experimental_option("prefs", prefs)
        options.add_argument("--no-sandbox")
        options.add_argument("--disable-dev-shm-usage")
        # Tarayıcı penceresi ekranın çeyreği kadar açılsın (sol üst köşe)
        chrome_w = self._screen_w // 2
        chrome_h = self._screen_h // 2
        options.add_argument(f"--window-size={chrome_w},{chrome_h}")
        options.add_argument("--window-position=0,0")

        self.log("Starting Chrome, please wait...")
        try:
            driver = uc.Chrome(options=options, version_main=get_chrome_version())
            driver.set_page_load_timeout(30)
            self._driver = driver
        except Exception as e:
            self.log(f"Could not start Chrome: {e}")
            self._finish()
            return

        main_window = driver.current_window_handle
        try: driver.get("chrome://downloads/")
        except: pass
        
        active_tasks = []
        failed_count = 0

        def safe_switch(handle):
            try:
                driver.switch_to.window(handle)
                return True
            except:
                return False

        def close_other_tabs(current_handle, main_handle):
            for t in driver.window_handles:
                if t != current_handle and t != main_handle:
                    try:
                        driver.switch_to.window(t)
                        driver.close()
                    except: pass
            safe_switch(current_handle)

        def do_single_click():
            xpaths = [
                "//*[(self::button or self::a or self::input) and ("
                "contains(translate(normalize-space(.), 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz'), 'download') or "
                "contains(translate(normalize-space(.), 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz'), 'indir'))]",
                "//a[contains(@href,'.rar') or contains(@href,'.zip') or contains(@href,'.bin') or contains(@href,'.exe') or contains(@href,'.iso')]"
            ]
            for xp in xpaths:
                for el in driver.find_elements(By.XPATH, xp):
                    try:
                        if el.is_displayed() and el.is_enabled():
                            driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", el)
                            time.sleep(0.3)
                            el.click()
                            return True
                    except: continue
            return False

        # ── Yardımcı: bu görevin snapshot'ından bu yana çıkan yeni crdownload'lar ──
        def get_new_crdownloads(task: DownloadTask) -> set:
            current = set(glob.glob(os.path.join(download_dir, "*.crdownload")))
            # Diğer görevlerin sahiplendiği dosyaları dışla
            claimed = {t.crd_path for t in active_tasks if t is not task and t.crd_path}
            return current - task.crd_snapshot - claimed

        while pending_urls or active_tasks:

            # --- 1. Sadece 1 sekmenin başlatma aşamasında olmasına izin ver ---
            is_initiating = any(
                t.state in ('NAVIGATING', 'WAIT_AD', 'CLICK2', 'WAIT_CRD')
                for t in active_tasks
            )

            if not is_initiating and len(active_tasks) < self.max_conc and pending_urls:
                url  = pending_urls.pop(0)
                task = DownloadTask(url, download_dir)

                # FIX: Thread-safe frame oluşturma
                evt = threading.Event()
                def _make_frame(t=task, e=evt):
                    frm = DownloadTaskFrame(self.downloads_scroll, t.filename)
                    frm.pack(fill="x", pady=2)
                    t.ui_frame = frm
                    e.set()
                self.after(0, _make_frame)
                evt.wait(timeout=2.0)

                active_tasks.append(task)

                task.state        = 'NAVIGATING'
                task.crd_snapshot = set(glob.glob(os.path.join(download_dir, "*.crdownload")))
                # FIX: Unconfirmed tespiti için tamamlanmış dosya snapshot'ı
                task.complete_snapshot = {
                    f for f in os.listdir(download_dir)
                    if not f.endswith('.crdownload')
                    and not f.endswith('.tmp')
                    and f != 'failed_links.txt'
                }

                try:
                    driver.switch_to.new_window('tab')
                    task.handle = driver.current_window_handle
                    driver.execute_script("window.location.href = arguments[0];", task.url)
                    task.timer = time.time()
                except Exception:
                    task.state = 'FAILED'

            # --- 2. State Machine ---
            done_tasks  = []
            total_speed = 0.0
            # NOT: chrome_sizes JS modern Chrome'da çalışmıyor (Shadow DOM değişti)
            # Boyut tahmini dosya sistemi + kullanıcı girişi üzerinden yapılıyor.
            
            for task in list(active_tasks):
                
                if task.state == 'NAVIGATING':
                    if safe_switch(task.handle):
                        try:
                            ready = driver.execute_script("return document.readyState;")
                            if ready == 'complete' or time.time() - task.timer > 15:
                                do_single_click()
                                task.state = 'WAIT_AD'
                                task.timer = time.time()
                                close_other_tabs(task.handle, main_window)
                                self._ui_task_status(task, 0.0, "First click sent...")
                        except Exception:
                            task.state = 'FAILED'
                    else:
                        task.state = 'FAILED'

                elif task.state == 'WAIT_AD':
                    # FIX: ÇİFT İNDİRME DÜZELTMESİ
                    # 1. tıklama zaten indirmeyi başlattıysa CLICK2'ye GEREK YOK!
                    # Yeni .crdownload oluştuysa direkt DOWNLOADING'e geç.
                    new_crds = get_new_crdownloads(task)
                    if new_crds:
                        task.crd_path  = new_crds.pop()
                        task.filename  = os.path.basename(task.crd_path).replace('.crdownload', '')
                        task.state     = 'DOWNLOADING'
                        task.prev_time = time.time()
                        self._ui_task_name(task, task.filename)
                        self._ui_task_status(task, 0.0, "Download started (first click)")
                    elif time.time() - task.timer > 2.5:
                        if safe_switch(task.handle):
                            close_other_tabs(task.handle, main_window)
                            task.state = 'CLICK2'
                        else:
                            task.state = 'FAILED'
                            
                elif task.state == 'CLICK2':
                    if safe_switch(task.handle):
                        do_single_click()
                        close_other_tabs(task.handle, main_window)
                        task.state = 'WAIT_CRD'
                        task.timer = time.time()
                        self._ui_task_status(task, 0.0, "Waiting for download...")
                    else:
                        task.state = 'FAILED'

                elif task.state == 'WAIT_CRD':
                    new_crds = get_new_crdownloads(task)
                    if new_crds:
                        task.crd_path  = new_crds.pop()
                        task.filename  = os.path.basename(task.crd_path).replace('.crdownload', '')
                        task.state     = 'DOWNLOADING'
                        task.prev_time = time.time()
                        self._ui_task_name(task, task.filename)
                        self._ui_task_status(task, 0.0, "Download started")
                    elif time.time() - task.timer > 45:
                        task.state = 'FAILED'
                        
                elif task.state == 'DOWNLOADING':
                    if task.crd_path and os.path.exists(task.crd_path):
                        task.crd_gone_count = 0
                        current_mb = os.path.getsize(task.crd_path) / (1024 * 1024)
                        now        = time.time()

                        delta_mb = current_mb - task.prev_mb
                        delta_t  = now - task.prev_time

                        if delta_mb > 0.01:
                            task.stall_time = 0
                        else:
                            task.stall_time += delta_t

                        # FIX: Sadece gerçek veri geliyorsa hız geçmişine ekle (0 MB/s ekleme)
                        if delta_t > 0 and delta_mb > 0:
                            task.speed_history.append(delta_mb / delta_t)
                            if len(task.speed_history) > SPEED_HISTORY_LEN:
                                task.speed_history.pop(0)

                        task.prev_mb   = current_mb
                        task.prev_time = now

                        avg_speed   = (
                            sum(task.speed_history) / len(task.speed_history)
                            if task.speed_history else 0.0
                        )
                        total_speed += avg_speed

                        # Boyut tahmini (chrome_sizes kaldırıldı — modern Chrome'da çalışmıyor)
                        if self.total_mb > 0:
                            est = float(self.total_mb)
                        else:
                            task.peak_mb = max(task.peak_mb, current_mb)
                            if avg_speed > 0.05 and current_mb > 5:
                                task.est_size_mb = max(
                                    current_mb + avg_speed * 120, task.peak_mb + 50
                                )
                            est = task.est_size_mb or max(current_mb + 50, 100.0)

                        pct     = min(current_mb / max(est, 0.001), 0.99)
                        spd_str = (
                            f"{avg_speed:.1f} MB/s" if avg_speed >= 1.0
                            else f"{avg_speed * 1024:.0f} KB/s" if avg_speed > 0
                            else "..."
                        )

                        # FIX: Negatif ETA önleme
                        remaining = max(est - current_mb, 0.0)
                        secs      = int(remaining / avg_speed) if avg_speed > 0 else 0
                        eta_str   = (
                            f"~{secs}s" if 0 < secs < 60
                            else f"~{secs // 60}m {secs % 60}s" if secs >= 60
                            else ""
                        )

                        self._ui_task_status(
                            task, pct,
                            f"{current_mb:.0f}/{est:.0f} MB | {spd_str} | {eta_str}"
                        )

                        if task.stall_time > 90:
                            task.state = 'FAILED'
                    else:
                        # crdownload dosyası kayboldu → bitti mi, koptu mu?
                        task.crd_gone_count += 1
                        if task.crd_gone_count >= 2:
                            if task.crd_path:
                                is_unconfirmed = 'Unconfirmed' in os.path.basename(task.crd_path)
                                if is_unconfirmed:
                                    # FIX: Unconfirmed tamamlandığında Chrome dosyayı gerçek adıyla
                                    # yeniden adlandırır — complete_snapshot ile yeni dosyayı bul
                                    current_complete = {
                                        f for f in os.listdir(download_dir)
                                        if not f.endswith('.crdownload')
                                        and not f.endswith('.tmp')
                                        and f != 'failed_links.txt'
                                    }
                                    new_complete = current_complete - task.complete_snapshot
                                    if new_complete:
                                        task.filename = new_complete.pop()
                                        task.state    = 'DONE'
                                    else:
                                        task.state = 'FAILED'
                                else:
                                    final_path = task.crd_path.replace('.crdownload', '')
                                    if os.path.exists(final_path):
                                        task.state = 'DONE'
                                    else:
                                        task.state = 'FAILED'
                            else:
                                task.state = 'FAILED'
                                
                # Bitme veya hata durumları
                if task.state == 'DONE':
                    self._ui_task_status(task, 1.0, "✔ COMPLETED")
                    completed_count += 1
                    done_tasks.append(task)
                elif task.state == 'FAILED':
                    self._ui_task_status(task, 0.0, "❌ FAILED / TIMED OUT")
                    failed_count += 1
                    failed_file = os.path.join(download_dir, "failed_links.txt")
                    with open(failed_file, 'a', encoding='utf-8') as f:
                        f.write(f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] {task.url}\n")
                    done_tasks.append(task)
                    
            # İşlemi bitenleri listeden çıkar ve sekmeyi kapat
            for task in done_tasks:
                if task.handle:
                    try:
                        driver.switch_to.window(task.handle)
                        driver.close()
                    except: pass
                active_tasks.remove(task)
                
            # Genel istatistikler
            spd_hdr = (
                f"{total_speed:.1f} MB/s" if total_speed >= 1.0
                else f"{total_speed * 1024:.0f} KB/s" if total_speed > 0
                else "0 KB/s"
            )
            self._set_progress(completed_count / max(1, total_files))
            self.log(f"Progress: {completed_count}/{total_files} | Total speed: {spd_hdr}")

            safe_switch(main_window)
            time.sleep(1)

        try:
            driver.quit()
        except Exception:
            pass
        self._driver = None

        self.log(f"✔ ALL TASKS FINISHED ({completed_count} completed, {failed_count} failed)")
        self._finish()

if __name__ == "__main__":
    app = App()
    app.mainloop()
