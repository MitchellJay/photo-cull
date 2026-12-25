"""Inference-only public coefficients, deliberately separate from each user's ledger."""

from pathlib import Path
import journey
import taste
from judging import DIMENSIONS, GENRES, require

ASSET = Path(__file__).resolve().parents[1] / "assets" / "preset.json"


def load(read):
    data = read(ASSET)
    require(data["version"] == 1 and data["dimensions"] == DIMENSIONS
            and data["signals"] == journey.NAMES, "Incompatible preset")
    for genre, factors in data["preference"].items():
        require(genre in GENRES and isinstance(factors, list) and len(factors) == len(DIMENSIONS)
                and all(type(v) in (int, float) and 0.65 <= v <= 1.35 for v in factors),
                "Invalid preference coefficients")
    return data


def profile(read, book, examples=False, genre=None):
    """A user's own feedback takes precedence, genre by genre. No invented votes."""
    result = taste.snapshot(book, examples, genre)
    for key, factors in load(read)["preference"].items():
        if (not genre or key == genre) and key not in result["genres"]:
            result["genres"][key] = dict(rounds=0, samples=0, comparisons=0,
                                          source="preset", factors=factors, examples=[])
    return result


def travel(read):
    """Use just the trained coefficients. No training observations or score histograms."""
    data = load(read)
    result = journey.initial()
    require(set(data["gates"]) == set(result["gates"]), "Invalid preset stages")
    for stage, gate in data["gates"].items():
        require(set(gate) == {"factors", "threshold", "batches", "context", "genre_bias", "role_bias"},
                "Invalid preset fields")
        result["gates"][stage].update(gate)
    journey.validate(result)
    return result
