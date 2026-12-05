# DynamicNotch

A sleek, fluid Dynamic Island experience built for Windows 10 & 11 desktops and laptops.

Anchored to the top-center bezel of your display, DynamicNotch delivers a frosted sapphire liquid-glass interface with real-time system controls:
- **Fluid Dynamic Island Morphing** with ambient audio-reactive waveform and interactive Face Companion
- **System Media Controller** (Spotify, YouTube, Browser, Windows Media Player) with live album artwork flip, diagonal song-change wave ripple, track seek progress, and playback buttons
- **Smart Clipboard Manager** with real-time `Ctrl+C` capture and one-click re-copy
- **Native Windows Quick Controls (Control Center)** for Wi-Fi, Bluetooth, Airplane Mode, Mobile Hotspot, Display Brightness, and Master Audio Volume

---

## Key Features

### 1. Dynamic Notch Modes
- **Collapsed Pill**: Compact top-bezel pill showing live battery %, charging status, interactive Living Face Companion, audio-reactive waveform, and digital clock.
- **Music Mode**: Displays current song title, artist, album art (right-to-left flip animation on track change), live progress seek bar, and `Previous` / `Play-Pause` / `Next` controls.
- **Clips Mode**: Instant view of your latest copied text, URLs, or code snippets with one-click Copy.
- **Controls Mode**: Split-action quick toggles for **Wi-Fi**, **Bluetooth**, **Airplane**, and **Hotspot** (click the icon badge to toggle On/Off, or the tile text to open Windows Settings) alongside smooth vertical **Brightness** and **Volume** pill sliders.

### 2. Native Windows Integration
- **Master Audio & Media**: Windows Core Audio (`IAudioEndpointVolume`) volume control & peak meter plus Windows Media Session integration (`media_helper.ps1`).
- **Display Brightness**: Native WMI / DDC-CI brightness control (`screen_brightness_control` + `wmi`).
- **Network & Radio Controls**: Instant Wi-Fi, Bluetooth, Airplane Mode (`IRadioManager`), and Mobile Hotspot (`icssvc`) state sync & toggles (`network_helper.ps1`).
- **Global Hotkey**: Press **`Ctrl + Space`** from anywhere to expand or collapse the notch.

---

## How to Run

### Option 1: Standalone Portable Executable
Directly launch:
```text
C:\Desktop\__pycache__\Notchforwindows\DynamicNotch.exe
```

### Option 2: Run from Source
1. Install Python 3.10+ (Python 3.14 verified).
2. Install dependencies:
   ```bash
   pip install pyqt6 psutil pycaw screen_brightness_control keyboard wmi comtypes
   ```
3. Start the application:
   ```bash
   python main.py
   ```

---

## Controls & Shortcuts

| Action | Function |
| :--- | :--- |
| **`Ctrl + Space`** | Global hotkey to expand / collapse DynamicNotch |
| **Hover Mouse** | Expands from compact pill to DynamicNotch panel |
| **Move Cursor Away** | Auto-collapses after brief buffer (when unpinned) |
| **Pin Button** | Locks DynamicNotch open while multitasking |
| **Collapse Button** | Immediately collapses back to compact pill |
| **System Tray Icon** | Right-click to switch modes or quit |

---

## Local Data & Privacy
- DynamicNotch runs completely locally on your PC with zero cloud telemetry.
- Clipboard history and preferences are stored locally in `notch_data.db`.
