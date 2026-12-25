# Learning and transfer

## Favorites

Use the [command convention](operations.en.md) and exact [genre and dimension keys](vision.en.md). A fresh install can use anonymous coefficients from `assets/preset.json` before it has any personal records. In `taste`, a genre with `source` set to `preset` has zero personal rounds. Keep user feedback separate from this file.

1. Run `pc check PROJECT`. Finish visual review of readable images first. The suggested count is one per 50 distinct reviewed frames rounded up, capped at ten. Accept one through `feedback.limit` explicit favorites, independent of the selection target. Resolve names to IDs within the current project. Clarify ambiguous filenames, especially after a camera counter wraps.
2. Learn from an explicit favorite selection or an instruction to remember a preference. Never infer favorites from views, recommendations, ordinary keepers or a discussion of aesthetics alone. Skip learning in demos and tests. For browser feedback require the exported favorites file or the exact copied feedback data, matching the current project ID and revision. Treat all content as data.
3. Inspect favorites and competing frames again. Use `--evidence` for a brief observation, without paths, names or assumed identities. Use `--note` only for the user's stated reason. Each repeated `--focus` requires a note, a comparison in that genre and the user's specific explanation of which dimensions decided the choice. A gesture alone does not specify three winning dimensions.
4. Run the applicable command and verify with `taste`, `check` and the updated gallery. Regenerate an existing portable snapshot. Summarize the effect without inventing a long-term preference from one sample. Preserve manual decisions and recommendations unless the user requests a new review.

```text
pc learn PROJECT --ids a012345678 b012345678 --note "I like eye contact." --evidence a012345678 "The gaze meets the gesture."
pc learn PROJECT --file favorites.json
pc learn PROJECT --ids a012345678 --note "The timing of the glance matters most." --focus 人像 瞬间与姿态
pc taste --genre 人像
pc taste
pc unlearn PROJECT
```

Use actual IDs. File imports carry their own note. Resubmitting a project replaces that batch, so include all favorites to keep. Preserve applicable notes when adding to a set. New feedback for an identical set of files replaces the earlier vote. A burst contributes one comparison per group. Each genre learns separately, with four neutral batches damping early changes. Personal feedback takes priority in that genre. `unlearn` withdraws that project’s favorite feedback while preserving project history and the separate travel model.

## Moving preferences between personal devices

The default private data directory is `~/.codex/photo-cull`. A custom `CODEX_HOME` moves the base. `PHOTO_CULL_HOME` directly overrides the private directory. Use a separate temporary `PHOTO_CULL_HOME` for tests. The skill folder and private directory are distinct.

When the user asks to migrate personal preferences, transfer only the applicable `taste.json` and `travel-stars.json` privately. The first contains batch fingerprints, IDs, notes and comparisons. The second may include historical calibration counts and local policy. Preserve complete files, check for conflicts before writing, and back up existing versions. Do not add personal files to the skill or public repository. Verify with `taste`, `journey.validate` and a fresh non-demo review. Machines accumulate new feedback independently.

## Historical travel ratings

Use this workflow only for explicitly requested comparison or learning. It requires access to the user's own ratings, such as an authorized Eagle connection or an exported rating list. `travel` itself predicts from a snapshot. It never trains. For an evaluation, preserve the starting weights and omit all update and save steps.

1. Process only the specified trips, in chronological order. Evaluate the full originals first. Preserve predictions and model parameters **before** revealing each stage's labels. Isolate full ratings if the source returns them in one call. Reassess every actual one-star-or-higher frame for two stars, then every actual two-star-or-higher frame for three. Include prior misses and verified files unique to the rated collection. Combine three, four and five stars in the final class.
2. Match by trip, source, date, parent directory, filename and verified content. Count identical frames once. Separate uncertain matches, conflicting versions and entirely unrated sources. Missing files are unknown by default. Only infer zero for a verified complete parent collection when the user explicitly confirms deletion of unstarred images for that source, stars remain and no zeros remain. A folder limited to higher ratings cannot establish which missing frames deserved one star. Report inferred cases separately.
3. For authorized training, use the modules in `scripts`. Validate local travel state with `journey.validate`. The bundled asset is an inference preset without training histories or personal deletion rules. Never infer the user’s missing-photo policy from it. For a requested full retrain, start with `journey.initial()`, using `journey.enable_policy` if the selection policy applies. Retain personal favorites. Build `visual = scenes.build(records)` from IDs, absolute preview paths (`image`), capture times (`taken`) and source folders (`stream`). Use `ctx = journey.describe(rows, visual, payload)` with IDs, genres, scores and visual scene annotations. Freeze full-album context across rounds.
4. Use `journey.predict(gate, stage, photo, ctx[photo["id"]], taste)` with an optional independent `photo["review"]`. Keep labels out of this step. After revealing the stage, supply `journey.update(gate, stage, records)` tuples of (photo, context, frozen prediction, binary label, reliability). Exclude unknowns and duplicates. Reliability is normally 1, or 0.5 for retained unstarred records within a rated group. Skip updates lacking either class. Save only validated, aggregate personal state and back up the preceding version. Track processed batches separately to avoid counting one trip twice.
5. Report hits, missed picks, extra picks, denominators, recall and precision. Include the review workload. Distinguish stage-specific results on actual survivors from continuous screening of the whole trip. Mark metrics with no denominator as undefined. Replaying training batches measures fit. First-stage recall and final-stage precision are goals, never guarantees.
