# Windows Notch AI 🌟

A modern, fluid, privacy-first **Dynamic Notch and Local AI Assistant** tailored for Windows 10 & 11 desktops and laptops.

Anchored to the top bezel of your display, Windows Notch AI provides a seamless blend of:
- **macOS Dynamic Island & Notch fluid morphing**
- **Local AI Intelligence (Ollama / offline models)**
- **Intelligent Clipboard Manager with instant AI Actions**
- **Native Windows Quick Controls (Master Audio Volume, Display Brightness)**
- **System Media Controller (Spotify, YouTube, Browser, Windows Media Player)**

---

## 🚀 Key Features

### 1. Dynamic Notch Topology & States
- **State 1 — Collapsed (Idle Pill)**: Minimal footprint (`210×34px`). Displays webcam dot, digital clock, battery indicator with charging state, and local AI connectivity status dot.
- **State 2 — Hover**: Smoothly reveals quick preview metrics (Active media, volume %, brightness %, AI state).
- **State 3 — Expanded (Control Center)**: Expands into a full glassmorphic dashboard (`540×390px`) featuring live CPU & RAM usage, quick sliders, tabbed navigation, and pinning mode (`📌`).
- **State 4 — AI Assistant Mode**: Interactive conversational chat with streaming tokens, model switcher, and one-click chat clearing.
- **State 5 — Media Center Mode**: Native Windows Media session listener displaying current song title, artist, vinyl animation, and playback buttons (`⏮`, `⏯`, `⏭`).
- **State 6 — Clipboard History Mode**: Real-time clipboard capture (`Ctrl+C`), type classification (URL, Code, Plain Text), search, one-click copy back, and pinning.
- **State 7 — AI + Clipboard Integration**: One-click AI action chips (`Summarize`, `Rewrite`, `Translate`, `Explain`, `Fix Grammar`, `Extract Key Points`) running directly against your copied content.

### 2. Local AI & Privacy-First Architecture
- **100% Offline & Private**: Connects locally to [Ollama](https://ollama.ai) at `http://localhost:11434` (or any custom OpenAI-compatible local server).
- **Zero Cloud Telemetry**: Clipboard history, conversations, and settings remain strictly stored in local SQLite database (`notch_data.db`).
- **Auto Model Discovery**: Automatically queries Ollama's local library and populates the model selector dropdown (e.g., `llama3`, `qwen`, `gemma`, `mistral`, `deepseek-r1`).
- **Streaming Generation**: Responses stream token-by-token with a real-time stop button (`⏹ Stop`).

### 3. Native Windows System Controls
- **System Volume**: Connects to Windows Core Audio (`IAudioEndpointVolume`) to reflect and set master volume with mute toggle.
- **Display Brightness**: Controls physical and internal display brightness using Windows WMI / DDC-CI (`screen_brightness_control`).
- **Global Hotkey**: Press **`Ctrl + Space`** from any application to summon the expanded notch with instant focus on the AI prompt box.

---

## 📦 How to Run

### Option 1: Standalone Portable Executable (No installation required)
Directly run:
```text
C:\Desktop\__pycache__\Notchforwindows\Windows-Notch-AI.exe
```

### Option 2: Run from Source
1. Install Python 3.10+ (Python 3.14 verified)
2. Install required dependencies:
   ```bash
   pip install pyqt6 psutil pycaw screen_brightness_control keyboard wmi
   ```
3. Start the application:
   ```bash
   python main.py
   ```

---

## 🧠 Setting Up Local AI (Ollama)

Windows Notch AI is designed to run with local models for maximum speed, privacy, and zero API costs.

1. Download and install **Ollama** from [ollama.com](https://ollama.com).
2. Start the Ollama local server:
   ```bash
   ollama serve
   ```
3. Pull your favorite model in terminal:
   ```bash
   # Llama 3
   ollama run llama3

   # Or Qwen 2.5
   ollama run qwen2.5

   # Or Gemma 2 / Mistral
   ollama run mistral
   ```
4. In Windows Notch AI, open **Settings** > **Local AI (Ollama)** and click **Test Connection**. Your installed models will instantly appear in the Model dropdown!

---

## ⌨️ Controls & Shortcuts

| Action | Function |
| :--- | :--- |
| **`Ctrl + Space`** | Global hotkey: Summon / Collapse Notch and focus AI input |
| **Hover Mouse** | Expands from compact pill to full dashboard |
| **Move Cursor Away** | Auto-collapses after 0.7s grace buffer (if unpinned) |
| **Click 📌 (Pin)** | Locks the notch open continuously while multitasking |
| **Click ▲ (Collapse)** | Immediately collapses back to compact pill |
| **`Enter` in AI Box** | Sends prompt to local AI model |
| **System Tray Icon** | Right-click to access quick menu or exit |

---

## 🔧 Troubleshooting

### 1. Local AI Offline
- **Symptom**: Notch displays `● Local AI Offline` in red.
- **Solution**: Ensure Ollama is running in background. Open terminal and run `ollama serve`. Verify by visiting `http://localhost:11434` in your browser.

### 2. No Local AI Model Found
- **Symptom**: Status shows `● No Models Installed`.
- **Solution**: Download a model by running `ollama pull llama3` or `ollama pull mistral` in PowerShell.

### 3. Media Controls Show "No active media session"
- **Symptom**: Music tab shows no song title.
- **Solution**: Open Spotify, YouTube in Chrome/Edge, or Windows Media Player and press play. The Windows Media session manager will broadcast track title and artist.

### 4. Brightness Slider Disabled
- **Symptom**: Brightness shows `N/A`.
- **Solution**: Some external desktop monitors over HDMI/DisplayPort lack DDC/CI communication. Laptop internal displays support brightness natively out of the box.

---

## 🛡️ Security & Privacy Notice

Windows Notch AI is strictly local:
- No network requests are made outside your local computer (`localhost:11434`).
- No clipboard text or history is ever sent to any third-party server.
- All conversation logs and settings are stored locally in `notch_data.db`.
- You can export, import, or wipe all stored data at any time under **Settings > Data & Privacy**.
