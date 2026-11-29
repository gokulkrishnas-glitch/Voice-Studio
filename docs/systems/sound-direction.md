# Multi-Emotion Delivery, Soundscapes & Foley Master Compositing

## Overview
This subsystem provides comprehensive theatrical voice direction, soundscape atmosphere integration, and Foley sound effect cue synchronization for movie scenes in Voice Studio.

It addresses four core director requirements:
1. **Multi-Emotion / Mixed-Emotion Phrasing**: Directing distinct emotional delivery within the same dialogue line (e.g. panic phrase followed by calm transition), with smart conditioning compiled for the Chatterbox model.
2. **Scene Atmosphere & Soundscapes**: Realistic ambient background sound beds (Coastal Beach Waves, Deep Forest Birds, Rainstorm Thunder, Urban Metropolis, Quiet Room Tone, Tavern Murmur, Sci-Fi Drone) with volume bed control and scene-wide persistence.
3. **Foley & Sound Effects (SFX) Cues**: Precision placement of transient Foley sound effects (Gunshot, Gun Cock, Door Slam, Footsteps, Sword Clash, Glass Shatter, Phone Ring, Thunder Crash, Punch Impact) anchored pre-line, in-line at timestamp offsets, or post-line.
4. **Master Scene Composite Audio Mixing & Export**: Real-time multi-track WebAudio mixing and server-side compositing combining dialogue, ambient soundscape bed (with acoustic speech ducking), and Foley cues into high-fidelity 24 kHz WAV master tracks.

---

## Architectural Components

### 1. Multi-Emotion Dialogue Engine (`backend/emotion_director.py`)
- **Phrase Partitioning & Lexical Analysis**: Splits dialogue by clause and punctuation boundaries (`!`, `?`, `...`, `,`), scoring phrases against emotional polarity lexicons.
- **AI Emotion Arc Predictor**: Heuristically and contextually maps dramatic shifts across clauses (e.g., rapid transition from panic into calm).
- **Chatterbox Model Formatting**:
  - Compiles prosody tags: `[emotion: panic] Run, the wolf is here! [/emotion] [emotion: calm] Shh, it is safe now. [/emotion]`.
  - Compiles detailed transition guidance into `direction_note` so Chatterbox and Sol synthesize distinct vocal dynamics while preserving character identity and vocal continuity.

### 2. Studio Soundscapes & Foley Synthesis (`backend/soundscapes.py`)
- **Procedural Sound Generation**: High-fidelity mathematical and acoustic synthesis producing 24 kHz 16-bit PCM WAV assets without external binary dependencies:
  - Soundscapes: `beach`, `forest`, `rain`, `city`, `room`, `tavern`, `scifi`, `train_journey`.
  - Foley SFX: `gunshot`, `gun_cock`, `door_slam`, `footsteps`, `sword_clash`, `glass_shatter`, `phone_ring`, `thunder`, `punch`, `train_horn`.
- **Acoustic Compositing Engine** (now `backend/mixdown.py`; see [export](export.md)):
  - Multi-track timeline alignment (lead-in, speech window, lead-out).
  - Background sound bed looping with -4.4 dB speech ducking during active dialogue.
  - Timestamp offset positioning of Foley sound cues.
  - Transparent peak limiter / soft normalization preventing clipping or distortion.

### 3. Database Schema & Persistence (`backend/store.py`)
- `scenes.ambience`: Stores default scene atmosphere `{ "type": "beach", "volume": 0.28 }`.
- `lines.emotion_arc`: JSON array of `EmotionSpan` (`id`, `phrase`, `emotion`, `confidence`).
- `lines.foley`: JSON array of `FoleyCue` (`id`, `sfx`, `label`, `position`, `offset`, `volume`).
- `lines.ambience`: Line-specific atmosphere override.
- `takes.composite_media`: Tracks the master rendered composite WAV file.
- `custom_sounds`: Stores uploaded, recorded and AI-generated ambience/effects/music with creative brief, duration, project scope, archive state and provider provenance. `sound_jobs` durably tracks the separate non-speech generation queue. See [Sound Library](sound-library.md).

### 4. REST API Endpoints (`backend/app.py`)
| Endpoint | Method | Description |
| :--- | :--- | :--- |
| `/api/lines/{line}/predict-emotion-arc` | POST | AI detection of phrase emotional shifts |
| `/api/scenes/{scene}/ambience` | PUT | Save scene-wide background atmosphere |
| `/api/lines/{line}/direction` | PUT | Save line direction with emotion arc, soundscape, and foley cues |
| `/api/soundscapes/ambience/{preset}/audio` | GET | Stream soundscape atmosphere audio |
| `/api/soundscapes/foley/{preset}/audio` | GET | Stream Foley sound effect audio |
| `/api/soundscapes/upload` | POST | Upload custom ambience or Foley audio clip |
| `/api/sounds` | POST | Add a validated, reusable ambience, Foley/SFX or music asset |
| `/api/sound-generations` | POST | Queue a structured ambience, Foley/SFX or music generation brief |
| `/api/sounds/{sound}/audio` | GET | Stream a reusable account-owned sound |
| `/api/lines/{line}/composite` | POST | Render master scene composite WAV |
| `/api/takes/{take}/composite-audio` | GET | Stream/download master scene composite WAV |

### 5. Interactive Frontend Studio (`frontend/src/`)
- **Direction Desk (`main.tsx`)**:
  - `🎭 Multi-Emotion Delivery`: Interactive phrase chips with emotion dropdowns, confidence tags, and "✨ AI Auto-Detect Emotion Arc" button.
  - `🌊 Scene Background Atmosphere`: Preset soundscape selector, bed volume slider, audition playback, and "Apply to Entire Scene Master" button.
  - `💥 Foley & Sound Effects Cues`: Cue list with play/delete actions, and a visual Cue Builder supporting pre-line, in-line (+timestamp), and post-line placement.
- **Master Composite Player (`Player.tsx`)**:
  - Track switcher: `🎬 Full Scene Mix (Master)` vs `🎙️ Dialogue Solo`.
  - Multi-track timeline visualizer:
    - Amplitude waveform with emotion color bands along the speech timeline.
    - Yellow cue pin markers at cue timestamps.
    - Soundscape atmosphere pill with live bed volume indicator.
  - One-click master download: `📥 Download Master Scene Mix (WAV)`.
