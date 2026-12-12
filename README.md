# YouTube Archetypes: Reach vs. Replay Value (2008–2026)

![YouTube Archetypes 2x2 Matrix](matrix_2x2.png)

Raw view counts treat a one-time clickbait spike the same as a video people rewatch for decades. Because the YouTube Data API v3 does not expose historical view curves over time, this project uses comment velocity, comment density, and LLM-audited comment sentiment to separate front-loaded virality from lasting replay value across **580 top-viewed videos from 36 creators (2008–2026)**.

## The Four Archetypes
- **Smash Hits:** High reach + high rewatch intent (e.g., Jenna Marbles, 2010)
- **Cult Classics:** Lower reach + high rewatch intent (e.g., Shane Dawson, 2018)
- **Viral Spectacles:** High reach + one-time viewing (e.g., MrBeast, 2023)
- **One-Watch:** Low reach + low retention (e.g., Zoella, 2013)

## Repo Contents
- `youtube_archetypes_pipeline.py` — Batch metadata extraction (YouTube Data API v3) and comment replay-intent classification.
- `youtube_archetypes_CLEAN_FOR_VIZ.csv` — Cleaned dataset of 580 videos with engagement density, comment lag, and archetype classifications.
- `matrix_2x2.png` — Visual breakdown of four textbook non-music extremes.

## Setup
Set `YOUTUBE_API_KEY` and `GEMINI_API_KEY` in your environment, then run `python3 youtube_archetypes_pipeline.py`.
