# Reel playbook

Read this before editing any reel. Aim: cinema-grade picture and sound, modern, aesthetic, engaging. Reels are in English, with captions burnt in.

## Look
- Colours: near-black #0B0B0F, off-white #F5F5F0, lime #C6FF3D as the one accent. Red #FF4D4D only for ghosting and strike-throughs. Orange #FFB020 only for the word NO.
- Type: Anton for headlines, captions and numbers. Inter for small text.
- Grade: presenter sharp and natural, room blurred, darkened and cooled. Light film grain, soft vignette.
- Two layouts: full-frame presenter for emotion, hook and payoff; presenter in a rounded 648x880 window at x216 y704 (lime corner brackets) with graphics above it.
- Cards: dark gradient, thin light border, 34 px radius, large lime number.

## Format
- 1080x1920, 30 fps, H.264, about 10 Mbps, AAC 256k.
- Keep text and faces out of the top 14%, bottom 35% and outer 6% of each side.
- Hook readable in the first second. Last frame matches the first so it loops.
- Deliver: reel, a no-music version, and a cover (text inside the centre square). Explain why there are two videos.

## Edit
- Cut to what they actually say, not the script. Remove pauses, false starts and repeats. Re-transcribe the cut to prove no word was lost.
- Something changes every 1 to 2 seconds. Snap-ins of 0.2 to 0.3 s with slight overshoot. Slow push-ins on presenter shots.
- Whip pan with motion smear between sections. Giant numeral behind their head for lists.
- Every graphic lands on the spoken word. No generic filler and no invented numbers, quotes, logos or messages.

## Captions
- Word by word, 2 to 4 words, phrased by sense. Anton 78 px, dark outline, key word lime, line top at about y 1157. Never over the mouth.

## Sound
- Voice first: repair clipping, high-pass near 78 Hz, small cut at 240 Hz, lift at 4 kHz, compress, de-ess, limit.
- Original beat near 120 BPM, each section restarting on its own downbeat. Pump under the kick, duck under the voice.
- Drop the drums for the payoff and bring them back for the call to action.
- Effects matched to action: whoosh on whips, impact on numbers, ticks on typing, ding on wins, riser into reveals. Keep them light when a key word starts on a cut.
- Master to about -14 LUFS, peak at or below -1.5 dB. Claude cannot hear audio, so ask the creator to listen before posting.

## Effects library
Source: https://github.com/Vibha-Ramprakash/claude-video-effects (56 effects, reviewed at commit 0d0b3aa, 4 Dec 2026).
- Setup: clone it, then `pip install mediapipe` (plus numpy, opencv-python, pillow). Needs ffmpeg.
- Test: `python3 scripts/fx.py <effect> in.mp4 check.png --start S --end E --still T --text "..." --opt color=#C6FF3D`. Swap the output for an .mp4 to render. Several at once: `--plan plan.json`.
- It adds no sound and no captions. Those come from this playbook.
- Licence: PolyForm Noncommercial 1.0.0, checked at commit 0d0b3aa. Noncommercial use only. For paid work, ask its author or build your own effects.
- Only the 20 effects below were tried, as single still frames on one talking-head clip. Motion was not checked.

| Use | Effects | Note |
|---|---|---|
| Best fit, use first | spotlight, led-sign, backdrop-word, slow-push, red-collage, locked-on | Set lime where a colour option exists. red-collage suits a "ghosted" hook |
| Good for a moment | messages, tape-label, reject-stamp, dot-reveal, liquid-glass-graph, speed-ramp | Raise anything sitting in the bottom 35%. Graphs need real numbers. messages must read as an illustration, never as a real chat |
| Only with headroom | huge-strike, headline-box, knockout-text, confetti-slam, todo, match-cut, pause-point, over-the-shoulder-zoom | On a close framing their head hid the text or the crop was too tight. Rebuild in the window layout instead |

Rules: two or three hero effects per reel, not ten. Recolour to the palette. Rebuild an effect in our own engine when the original clashes with the look.

## Filming notes for the creator
- Sit further back with clear space above the head: most of these effects put text there.
- Send original files, 1080p or 4K.

## Checks before delivery
Names spelled right, captions in sync, nothing under Instagram's buttons, facts sourced, loudness, clean loop, frames viewed across the whole timeline.
