"""Chart one audio file end to end without the UI and print a report.
Usage: .venv\\Scripts\\python.exe -m hdc.selftest "path\\to\\song.mp3" """
import shutil
import sys
import time
from collections import Counter
from pathlib import Path

from . import export, pipeline, store


class Job:
    def __init__(self):
        self.t0 = time.time()

    def step(self, name, frac):
        print(f"[{time.time() - self.t0:6.1f}s] {int(frac * 100):3d}% {name}", flush=True)

    def log(self, s):
        print(s, flush=True)


def main():
    src = Path(sys.argv[1])
    meta, art = pipeline.read_tags(src)
    pid = store.new_project({**pipeline.guess_from_name(src.name), **meta},
                            {"kind": "file", "name": src.name, "file": "source" + src.suffix.lower()})
    d = store.project_dir(pid)
    shutil.copy(src, d / ("source" + src.suffix.lower()))
    if art:
        (d / "album.jpg").write_bytes(art)
    import torch
    print("GPU:", torch.cuda.get_device_name(0) if torch.cuda.is_available() else "none (CPU)")
    pipeline.process(pid, Job())
    p = store.load(pid)
    print("project:", pid, "|", p["meta"].get("artist"), "-", p["meta"].get("title"))
    print("beat map:", p["beat_info"])
    print("beats:", len(p["beats"]), "bars:", len(p["measures"]))
    names = {(0, False): "kick", (1, False): "snare", (2, True): "hi-hat", (3, True): "ride", (4, True): "crash",
             (2, False): "tom 1", (3, False): "tom 2", (4, False): "floor tom"}
    c = Counter(names.get((n["lane"], n["cym"]), "?") for n in p["notes"])
    print("notes:", len(p["notes"]), dict(c))
    r = export.export_sng(pid, overwrite=True)
    print("exported:", r["path"])
    print("analysis took", p.get("analysis_seconds"), "s")


if __name__ == "__main__":
    main()
