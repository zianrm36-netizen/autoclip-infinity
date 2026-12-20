# Legacy ENGINE Archive

**Archived:** 2026-12-20
**Source:** /sdcard/AUTOCLIP/ENGINE/ + /sdcard/AUTOCLIP/autoclip.py
**Status:** FROZEN — reference only, NOT executed

## Purpose
Snapshot of local pipeline scripts before full-cloud migration (M5).
Kept as reference for logic parity verification during migration.
Will be deleted from local storage at M5.9 AFTER cloud parity proven (M5.8).

## Files (8)
| File | Role |
|---|---|
| autoclip.py | old-gen 30s vertical clip via ffmpeg |
| clean_subtitle.py | clean SRT (FULL_VIDEO_ONLINE -> FULL_VIDEO_CLEAN) |
| split_subtitle.py | split SRT (max 7 words/segment) |
| harp_engine.py | HARP v1 (SRT-based) |
| harp_engine_v2.py | HARP v2 (SRT keyword: HOOK/ATTENTION/REVEAL/PAYOFF) |
| renderer.py | renderer v1 (ffmpeg clip cut from HARP_CANDIDATES.json) |
| renderer_v2.py | renderer v2 (from HARP_CANDIDATES_V2.json + FULL_VIDEO_CLEAN.srt) |
| renderer_v2_backup.py | backup of renderer v2 |

## Migration Mapping (M5)
- clean_subtitle.py -> M5.1
- split_subtitle.py -> M5.2
- harp_engine_v2.py -> M5.3
- scripts/harp/analyzer.py (visual HARP) -> M5.4
- renderer_v2.py -> M5.5

## Not Archived (intentional)
- autoclip.pypython autoclip.py (typo duplicate, identical to autoclip.py)
- ENGINE/INFINITY/ (already mirrored at repo root)
- ENGINE/__pycache__/ (gitignored)
