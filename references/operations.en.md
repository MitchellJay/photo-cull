# Running Photo Cull

Use the actual skill directory. The examples use `pc` as shorthand for an interpreter and `scripts/cull.py`. In PowerShell, replace `pc` with `& $py -X utf8 $tool` after setting these variables.

```powershell
$base = if ($env:CODEX_HOME) { $env:CODEX_HOME } else { "$HOME/.codex" }
$py = "$base/skill-envs/photo-cull/Scripts/python.exe"
if (!(Test-Path -LiteralPath $py)) { $py = "python" }
$tool = "$base/skills/photo-cull/scripts/cull.py"
& $py -X utf8 $tool --help
```

On macOS or Linux, use an interpreter with the required decoders, for example `"$HOME/.codex/skill-envs/photo-cull/bin/python" -X utf8 "$HOME/.codex/skills/photo-cull/scripts/cull.py"`. Adapt both paths when using a custom installation. Check each exit status.

## Scan or resume

```text
pc scan "Photos" "Review" --mode shoot --target 12 --title "Coast" --brief "Include both people and places"
pc check "Review"
pc queue "Review"
pc queue "Review" --sheet 1
pc queue "Review" --group G001 --limit 30
pc queue "Review" --errors
pc crop "Review" a012345678 0.64 0.36 --size 720
```

- Use one input file or folder. The project must be new and outside the originals. Use separate projects for unrelated files if the user disallows copying. Omit `--target` for open-ended selection. Use `shoot`, `edited` or `series` according to the [rubric](vision.en.md).
- A new project snapshots preference multipliers. The user's records take priority by genre, with bundled coefficients for other genres. `--no-taste`, `--demo` and `--profile FILE` disable automatic preferences and learned travel parameters. A custom profile supplies its own multipliers.
- `queue` prints a summary followed by up to 12 pending records by default. Rerun after each review without incrementing the offset. For fixed lists use `--offset` and `--limit`. Read the images at the reported paths. Printed group IDs on original sheets can become stale after regrouping.
- `exact` links a byte-identical file to the first copy. Blur and clipping measurements can guide a closer look. Noise increases apparent sharpness. Inspect the actual subject.
- Crop centers use normalized coordinates from top left (0,0) to bottom right (1,1) after orientation correction. Sizes range from 32 to 4096 pixels. RAW crops refer to the embedded preview. Animated and multipage inputs use the first frame.

## Record reviews

Write a UTF-8 JSON array or JSON Lines batch. Replace example IDs with real ones from the project and use exact [genre keys and score order](vision.en.md). In these examples `PROJECT` stands for the specific review directory.

```jsonl
{"id":"a012345678","genre":"人像","scores":[9,9,8,7,7,9,7,9,7,9],"detail":"局部","decision":"keep","reason":"The glance meets a hand entering from the left. Crop the bright strip on the right."}
{"id":"b012345678","genre":"人像","scores":[8,6,8,7,7,9,7,6,6,6],"detail":"预览","decision":"review","reason":"A clean frontal portrait, though the gesture has ended."}
{"group":"G001","winner":"a012345678","second":"b012345678","why":"The hand and glance coincide in the first frame. The second works for a simpler headshot."}
```

| Field | Accepted values |
|---|---|
| `decision` | `keep` select, `review` hold for another look, `pass` leave out |
| `detail` | `总览` sheet, `预览` preview, `原图` original, `局部` full-resolution crop, `内嵌预览` embedded preview |
| `group` | Omit to keep grouping. Use a shared ID to regroup or an empty string to separate a frame |
| `order`, `role` | For each series pick supply a consecutive integer from 1 and a short description of its purpose |

A sheet alone cannot justify a keeper. Use `内嵌预览` even for a magnified RAW preview. For a RAW preview under 640 pixels on the long side, use `review` and explain the limit. Keep unseen frames pending. Mark undecodable files separately.

Submit comparisons only after reviewing all members, including those in the same batch. When a group has keepers, its winner must be one. Otherwise still identify the strongest relative option. Omit `second` unless it offers a useful alternative. Corrections invalidate affected comparisons, so record them again.

```text
pc review PROJECT PROJECT/review-01.jsonl
pc review PROJECT PROJECT/corrections.jsonl --replace
pc proof PROJECT --use recommended
pc proof PROJECT --group G001
pc proof PROJECT --top 24
pc check PROJECT --strict
pc render PROJECT
pc portable PROJECT
```

Use `--replace` only for deliberate corrections with complete rows. Do not hand-edit `project.json` or write concurrently. The project keeps earlier review snapshots in `history`. Start a separate project if originals changed. The proof sheet shows viewing order with numbered badges. Inspect it for missed high-scoring alternatives and repetition. Strict checks exit with status 2 on unreadable files, pending work, missing comparisons, target discrepancies or sequence problems. Explain unresolved issues and retain the user's original target.

## Travel ratings

```text
pc travel PROJECT --scene-proof
pc travel PROJECT --context CONTEXT.json
pc travel PROJECT --context CONTEXT.json --reviews REVIEWS.json
pc travel PROJECT --context CONTEXT.json --baseline
```

1. After scoring, inspect the new scene sheets. Each anchor represents a scene. Its selection as anchor says nothing about whether it should be the final pick. Scene and near-duplicate group IDs are local to this run, separate from ordinary gallery groups.
2. Fill the generated `anchors.json` and pass its path as `CONTEXT.json`. Use **T** for transport or arrival, **L** for a landmark or local feature, **P** for a person in a place, **H** for people or interaction, **E** for events, **C** for food, exhibits or details, **N** for nature or animals, **O** for ordinary scenes, **X** for reference-only or unusable material. Remove uncertain keys. If scene review is unavailable, disclose the use of genre estimates.
3. Use optional `photos` entries for a single-frame role or memory override. Include a visible reason. Scores 1–3 suggest interchangeable records, 4–6 help establish place or process and 7–9 document distinctive interactions or events. Check small subjects, backlit faces and overlooked trip milestones. Avoid guessing who is related.

```json
{"anchors":{"a012345678":"L"},"photos":{"b012345678":{"role":"P","memory":8,"note":"The hand lines up with the distant tower in this frame alone."}}}
```

4. Optional `REVIEWS.json` maps IDs to one or two integer marks in the range 1–9. For example, `{"a012345678":[7,8],"b012345678":[6]}` records the second and third reviews for one frame and just the second for another. Enter only rounds visually reassessed. Each mark supplies 32% of that stage’s base before scene adjustments.
5. The script uses personal travel parameters first, then the bundled preset. The final JSON field `weights` reports `local`, `preset` or `baseline`. `--baseline` uses initial travel weights while retaining the project's saved ten-dimension preferences. Each stage has its own score and threshold. A margin is the score minus that threshold. Count consecutive nonnegative margins from stage one to get the suggested rating from zero through three. Three includes higher ratings. Missing independent reviews yield estimates. Scores are not probabilities.
6. Inspect one-star review flags and several three-star candidates in a single scene. Compare timing and expression before choosing complementary moments. The four extra signals cover memory value, scene representation, relative strength within a group and novelty across scenes. They adjust travel scores separately from the ten visual marks. Travel outputs refresh `travel.en.csv` and `travel.csv`. Save earlier results separately before comparisons.

For explicit historical evaluation or training, follow [learning and transfer](learning.en.md#historical-travel-ratings).

## Manual decisions and export

```text
pc apply PROJECT decisions.json
pc profile PROJECT profile.json
pc export PROJECT NEW_DEST
pc export PROJECT NEW_DEST --use effective
pc export PROJECT NEW_DEST --use recommended
```

- `gallery.html` needs the local `previews` and `thumbs` directories. `report.en.csv` and `report.csv` reflect saved project state. For up to 64 MiB of preview and thumbnail data, `portable` embeds these files in a private `portable.html` snapshot. Regenerate after changes.
- Browser edits stay drafts until exported. `apply` imports the complete manual decision set and profile, replacing earlier manual choices. Use `--allow-older` only for a confirmed older revision of this project. Favorite feedback uses a [different import](learning.en.md).
- A reusable profile contains a name, notes and ten factors in rubric order. Each factor ranges from 0.25 to 2. For example, `{"name":"Gesture","notes":"Favor movement and eye contact.","factors":[1,1.4,1,1,1,0.9,1,1.5,1,1]}`. Changing weights recalculates scores and rank. Revisit the images before changing visual choices.
- Only export copies when requested. The default `manual` copies explicit manual keepers. `effective` includes recommendations subject to manual changes. `recommended` respects manual exclusions and skips manual additions. The new destination must be outside the project and source. Preserve filenames and subdirectories. RAW and JPEG have separate IDs. Check completion and report partial copies without removing or overwriting anything.
