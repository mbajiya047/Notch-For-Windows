# DynamicNotch

A sleek, fluid Dynamic Island experience built for Windows 10 & 11 desktops and laptops.

Anchored to the top-center bezel of your display, **DynamicNotch** delivers a frosted sapphire liquid-glass interface with real-time system controls, interactive music playback, clipboard tools, and one-click GitHub updates.

---

## Key Features

### 1. Dynamic Notch & Top Bar
- **Compact Pill (`224×32`):** Shows live battery percentage & charging bolt, interactive Living Face Companion, audio-reactive waveform, and digital clock.
- **Hover Expand & Auto-Collapse:** Expands smoothly on hover (`450×88` or `450×152`) and automatically collapses back cleanly when the cursor moves away (unless pinned).
- **Settings Gear & Live Update Badge:** Positioned directly between the smile companion and battery percentage; displays a cyan dot when a newer version is published on GitHub.

### 2. Music Mode
- Displays live track title, artist, and album artwork with a right-to-left 3D flip animation + circular liquid wave ripple when songs change.
- **Interactive Scrub Bar & Reverse Rewind:** Click, drag forward/backward, or use the mouse wheel (`±5s`) on the glowing progress slider to seek (`TryChangePlaybackPositionAsync`); switching tracks sweeps the progress bar smoothly in reverse back to `0:00`.
- **Universal Audio Waveform:** Captures real-time peaks across all active audio endpoints (Speakers, Bluetooth headphones/earbuds, USB audio) and keeps flowing smoothly during active playback even with muted/disconnected outputs.

### 3. Clips Mode
- Instant view of your latest copied text, URLs, or code snippets with one-click re-copy.

### 4. Controls Mode (Control Center)
- **Split-Action Quick Toggles:** Wi-Fi, Bluetooth, Airplane Mode, and Mobile Hotspot tiles in Modern Rounded Display typography (`Arial Rounded MT Bold` + `Dubai`) — click the circular icon to toggle On/Off, or the label area to open Windows Settings.
- **Smooth Vertical Pill Sliders:** Display Brightness (`WMI` / `DDC-CI`) and Master Volume (`IAudioEndpointVolume`) sliders.

### 5. Settings & Built-in Auto-Updater
- **One-Click GitHub Self-Update:** Checks `version.json` on GitHub (`mbajiya047/Notch-For-Windows`), downloads verified updates (`PE` + `SHA-256`), replaces `DynamicNotch.exe`, and relaunches automatically (or runs `git pull --ff-only` when executed from a `git clone`).
- **Quick Preferences:** Toggle **Auto-Update**, toggle **Launch at Startup**, and **Clear Clips**.

---

## How to Run

### Option 1: Standalone Portable Executable (Recommended)
1. Download `DynamicNotch.exe` from this repository.
2. Place it in a regular user folder (e.g., Desktop or Downloads) and run `DynamicNotch.exe`.
3. Future releases can be installed directly inside the app via **Settings (gear icon) → Check Update / Update**.

### Option 2: Run from Source
1. Install Python 3.10+ (Python 3.14 verified).
2. Install runtime dependencies:
   ```bash
   pip install -r requirements.txt
   ```
3. Launch the application:
   ```bash
   python main.py
   ```

### Option 3: Build Standalone Executable
```bash
pip install pyinstaller
pyinstaller --clean -y --distpath . DynamicNotch.spec
```
The compiled executable will be written to `DynamicNotch.exe`.

---

## Controls & Shortcuts

| Action | Function |
| :--- | :--- |
| **`Ctrl + Space`** | Global hotkey to expand / collapse DynamicNotch |
| **Hover Mouse** | Expands from compact pill to DynamicNotch panel |
| **Move Cursor Away** | Auto-collapses cleanly when outside (unless pinned) |
| **Scrub / Wheel on Music Bar** | Seek forward/backward in the active track (`±5s` on scroll) |
| **Pin / Collapse Buttons** | Lock open while multitasking or collapse immediately |
| **System Tray Icon** | Right-click to switch tabs, check updates, or quit |

---

## Local Data & Privacy
- DynamicNotch stores clipboard history and preferences strictly locally in `notch_data.db` (kept next to `DynamicNotch.exe` when writable, or `%LOCALAPPDATA%\DynamicNotch`).
- Network requests are only made when checking for or downloading updates from `github.com/mbajiya047/Notch-For-Windows` and when fetching missing album art metadata.
