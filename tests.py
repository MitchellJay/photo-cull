"""Offline smoke tests. All inputs, decisions and local profiles are synthetic."""
from pathlib import Path
import csv
import hashlib
import json
import os
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from PIL import Image

ROOT = Path(__file__).resolve().parent


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class PublicSkill(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.store = self.tmp / "profile"
        self.home = self.tmp / "test home"
        self.env = dict(os.environ, CODEX_HOME=str(self.home), PHOTO_CULL_HOME=str(self.store))
        self.skill = self.home / "skills/photo-cull"
        self.project = self.tmp / "review"
        self.run_py(ROOT / "install.py", "--no-deps")
        self.preset = self.skill / "assets/preset.json"

    def run_py(self, *args):
        run = subprocess.run([sys.executable, "-B", "-X", "utf8", *map(str, args)], env=self.env,
                             cwd=self.tmp, capture_output=True, encoding="utf-8")
        self.assertEqual(run.returncode, 0, run.stderr)
        return run.stdout

    def cli(self, *args):
        return json.loads(self.run_py(self.skill / "scripts/cull.py", *args))

    def test_profile_precedence(self):
        p = self.cli("taste")
        self.assertEqual(p["rounds"], 0)
        self.assertEqual(p["genres"]["人像"]["source"], "preset")
        self.assertFalse(self.store.exists())
        self.run_py(ROOT / "install.py", "--no-deps")
        self.assertEqual(p, self.cli("taste"))

    def test_roundtrip(self):
        path = self.tmp / "测试"
        path.mkdir()
        for i in range(2):
            im = Image.new("RGB", (800, 600), "teal")
            im.paste("white", (130+i*5, 50, 250+i*5, 430))
            im.save(path / f"frame{i}.jpg")
        before = {p: sha(p) for p in [*path.iterdir(), self.preset]}
        self.cli("scan", path, self.project, "--target", 1)
        def project():
            return json.loads((self.project / "project.json").read_text("utf8"))
        frames = project()["photos"]
        a,b = [r["id"] for r in frames]
        marks = [dict(id=r["id"], genre="人像", scores=[7,9-i,7,6,7,7,7,8,7,7], detail="预览",
                      group="G001", decision="pass" if i else "keep", reason="Test fixture")
                 for i, r in enumerate(frames)]
        marks.append(dict(group="G001", winner=a, second=b, why="Compare the two positions."))
        records = self.tmp / "marks.json"
        records.write_text(json.dumps(marks),encoding="utf8")
        self.cli("review", self.project, records)
        self.cli("check", self.project, "--strict")
        self.assertEqual(self.cli("travel", self.project)["weights"], "preset")
        self.assertEqual(self.cli("travel", self.project, "--baseline")["weights"], "baseline")
        for filename in ["report", "travel"]:
            with (self.project / (filename+".en.csv")).open(encoding="utf-8-sig") as handle:
                lines = list(csv.reader(handle))
            self.assertEqual(len(lines), 3)
            self.assertEqual(lines[0][0], "ID")
            self.assertEqual(lines[1][2], "Portrait")
        self.assertNotIn("__DATA_JSON__", (self.project / "gallery.html").read_text("utf8"))
        self.cli("learn", self.project, "--ids", a)
        self.assertEqual(self.cli("taste")["genres"]["人像"]["rounds"], 1)
        self.cli("unlearn", self.project)
        self.assertEqual(self.cli("taste")["genres"]["人像"]["source"], "preset")
        self.assertEqual(before, {p:sha(p) for p in before})
        self.cli("scan", path, self.tmp / "neutral", "--no-taste")
        neutral = json.loads((self.tmp / "neutral/project.json").read_text("utf8"))
        self.assertEqual(neutral["taste"]["genres"], {})


if __name__ == "__main__":
    unittest.main()
