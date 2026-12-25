# Photo Cull · 拾光选片

**English** · [简体中文](README.zh-CN.md) · [Install](#install) · [How the travel preset works](#travel-ratings) · [MIT](LICENSE)

**Which frame would you keep, and why?** Photo Cull is a Codex skill for photographers who come home with dozens of variations on the same moment. It compares nearby frames, explains what changed and builds a gallery where you make the final call.

![Illustrated burst. In frame 02 the bird clears the ridge and its wings open against the sky.](assets/burst.svg)

*An illustrated example. In frame 01 the bird overlaps the ridge. In 02 the wings lift into open sky. In 03 the near wing crosses the horizon. Same light, same subject, different silhouette.*

## Try a real shoot

```text
$photo-cull
Review the photos in ~/Pictures/Weekend. Pick 20 for a travel album.
Compare similar frames. Keep the best gesture, even if a neighboring
frame is slightly sharper. Explain close calls and show the runners-up.
Give me a gallery, travel stars and an English CSV. Leave originals alone.
```

- **See what won the comparison.** Ask about a hand, a glance or the shape of a windblown coat. Inspect a full preview or crop before deciding a close call.
- **Edit for a purpose.** Cull a shoot, shortlist finished work or sequence a portfolio. Ten visual criteria use different weights across 15 genres and three modes.
- **Keep the story of a trip.** An ordinary station photo may be the only record of a departure. Four additional signals consider the memory, how well the frame represents the scene, how it compares with its neighbors and what it adds to the album.
- **Teach it your taste.** Choose 1–10 favorites and optionally say why. Explicit feedback adjusts future reviews of the same genre on your machine. You can revise or withdraw it.
- **Review in English or Chinese.** Switch languages in the HTML gallery, compare frames, mark keepers and export your decisions. Codex writes the review in the language you request.

## Install

Use a vision-capable Codex session with local file access, Python 3.11+ and Git. The simplest option is to paste this into Codex.

```text
Install the photo-cull skill from https://github.com/MitchellJay/photo-cull
using its install.py. Use --extras for RAW and HEIC support.
Check that the bundled preset loads. Preserve existing preferences.
```

Or install from a terminal. On Windows, substitute `py -3` for `python3`.

```sh
git clone https://github.com/MitchellJay/photo-cull.git
cd photo-cull
python3 install.py --extras
```

Omit `--extras` for a Pillow-only install. The installer creates a dedicated environment under `$CODEX_HOME/skill-envs/photo-cull` and installs the skill under `$CODEX_HOME/skills/photo-cull`. The default base is `~/.codex`. Existing files with different contents stop the installation. Restart Codex and type `$photo-cull` in a new chat.

If you already have Pillow 10.1+ in a suitable interpreter, use `--no-deps` and point Codex to that interpreter. RAW support uses embedded previews. Check fine focus against the full-resolution original. Eagle is optional.

## Travel ratings

The included [preset](assets/preset.json) was calibrated on **20 travel albums from one photographer**. It gives new users a starting point. Local genre preferences and a local travel model take precedence over their respective defaults.

| Stage | Question | Threshold | Albums used |
| --- | --- | ---: | ---: |
| 1 ★ | Would it be a loss to skip this moment? | 53.980 | 20 |
| 2 ★ | Is it strong enough for a closer edit? | 67.686 | 15 |
| 3 ★ | Would you show it as a highlight? | 72.000 | 15 |

Each stage scores the image separately. The suggested rating counts consecutive passes from the first stage, with 3 meaning three or more. A score of 75 at stage one does **not** guarantee three stars. The first pass favors recall, the last favors precision. Actual results depend on your photographs and goals. Use scores for ranking. They do not measure probability.

For a neutral comparison, start a fresh scan with `--no-taste`. For an existing project, `travel --baseline` bypasses travel calibration while preserving its saved preference snapshot.

## What stays on your machine

| Output | What it contains |
| --- | --- |
| `gallery.html` | Interactive contact sheet, side-by-side comparison, reasons, decisions and favorites. Keep the preview folders beside it. |
| `report.en.csv` · `report.csv` | English and Chinese columns for base and preference scores, rank, the ten criteria and review decisions. |
| `travel.en.csv` · `travel.csv` | Travel mode adds suggested stars, margins, scene context, group rank and review flags. |

The Python tools prepare images and apply scoring rules locally. **Codex performs the visual review.** Images shown to Codex are processed by the active model service. Local preparation alone leaves the images unreviewed. No separate image model key is required.

The public preset contains numerical coefficients and aggregate counts. No training photos, album names, personal notes, image IDs or individual rating records are distributed. Keep your local reports and galleries private. Browser marks remain drafts until you export the corresponding JSON and ask Codex to apply it. Only an explicit export request copies original files.

## Explore further

- [Commands and formats](references/operations.en.md) · [Visual rubric](references/vision.en.md) · [Learning and undo](references/learning.en.md)
- Run `python3 tests.py` from the repository with Pillow installed to exercise a synthetic review, bilingual exports, preset loading and feedback withdrawal.
- Some internal keys, CLI diagnostics and data labels remain in Chinese for compatibility. The English reference maps these values. Free-text comments stay in the language they were written in.

[MIT License](LICENSE) · [中文介绍](README.zh-CN.md)
