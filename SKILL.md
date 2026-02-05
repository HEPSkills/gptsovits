---
name: gptsovits
description: Text-to-speech using GPT-SoVITS. Use when the user requests voice generation or high-quality Kurisu Makise TTS.
---

# GPT-SoVITS TTS Skill

This skill uses a GPT-SoVITS API (usually running on a remote WSL/Linux host via SSH tunnel) to generate high-quality voice.

## Usage

Use the provided script to generate audio. It handles SSH tunneling to `wsl01` and model loading automatically.

### Generate TTS

```bash
python3 {baseDir}/scripts/tts.py [text] [outpu_path] [lang (optional)] 
```

- **Arguments**:
  - `text`: The text to speak.
  - `output_path`: Path to save the wav/opus file. (use .opus for Telegram compatibility)
  - `lang`: Language code (`zh`, `ja`). Defaults to `zh` for Chinese + English, `ja` for Japanese.

### Delivery

Always use the `message` tool with `action: send` and the `filePath` returned by the script (marked with `MEDIA:`) to deliver the audio to the user.
