"""Install the public Photo Cull skill, without copying or changing any personal profiles."""
from pathlib import Path
import argparse
import os
import subprocess
import sys

SOURCE = Path(__file__).resolve().parent
HOME = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex").expanduser()
TARGET = HOME / "skills" / "photo-cull"
ENV = HOME / "skill-envs" / "photo-cull"
PYTHON = ENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
FILES = [
    "SKILL.md", "agents/openai.yaml", "assets/gallery.html", "assets/preset.json",
    *[f"scripts/{name}.py" for name in ("cull", "english_csv", "ingest", "journey", "judging",
                                      "ladder", "preset", "scenes", "taste")],
    *[f"references/{key}{lang}.md" for key in ("learning", "operations", "vision") for lang in ("", ".en")],
]


def main():
    flags = argparse.ArgumentParser(description=__doc__)
    flags.add_argument("--extras", action="store_true", help="Install optional RAW and HEIC decoders")
    flags.add_argument("--no-deps", action="store_true", help="Use an existing environment with Pillow")
    args = flags.parse_args()
    if sys.version_info < (3, 11):
        raise SystemExit("Please use Python 3.11 or later.")
    plan = []
    for name in FILES:
        src, dest = SOURCE / name, TARGET / name
        if not src.is_file() or src.is_symlink() or not src.resolve().is_relative_to(SOURCE):
            raise SystemExit(f"Incomplete download or linked source: {src}")
        if (TARGET.is_symlink() or dest.is_symlink() or not dest.resolve().is_relative_to(TARGET.resolve())
                or dest.exists() and (not dest.is_file() or src.read_bytes() != dest.read_bytes())):
            raise SystemExit(f"Stopped to preserve an existing or linked file: {dest}")
        if not dest.exists():
            plan.append((dest, src.read_bytes()))
    python = PYTHON
    if args.no_deps:
        python = PYTHON if PYTHON.is_file() else Path(sys.executable)
    else:
        if not PYTHON.is_file():
            if ENV.exists():
                raise SystemExit(f"An incomplete environment already exists at {ENV}")
            subprocess.run([sys.executable, "-m", "venv", str(ENV)], check=True)
        packages = ["Pillow>=10.1"]
        if args.extras:
            packages.extend(["rawpy", "pillow-heif"])
        subprocess.run([str(PYTHON), "-m", "pip", "install", *packages], check=True)
    verify = ("import sys, PIL; from PIL import Image; "
              "sys.exit(0 if sys.version_info >= (3,11) and "
              "tuple(map(int,PIL.__version__.split('.')[:2])) >= (10,1) else 1)")
    subprocess.run([str(python), "-c", verify], check=True)
    if args.extras:
        subprocess.run([str(python), "-c", "import rawpy, pillow_heif"], check=True)
    for dest, data in plan:
        dest.parent.mkdir(parents=True, exist_ok=True)
        with dest.open("xb") as out:
            out.write(data)
    subprocess.run([str(python), "-B", "-X", "utf8", str(TARGET / "scripts/cull.py"), "taste"],
                   check=True, stdout=subprocess.DEVNULL)
    print("Photo Cull • 拾光选片", TARGET)
    print("Restart Codex and use $photo-cull in a new chat. 重启 Codex 后，在新对话中调用。")


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    main()
