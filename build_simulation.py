"""Pack the same game rules for standalone bot deployment."""
import gzip
import re
from pathlib import Path


def build():
    root = Path(__file__).resolve().parent
    app = root.parent / "telegram miniapp"
    files = re.findall(r'src="(js/(?:data|core|game)/[\w/]+\.js)', (app / "index.html").read_text(encoding="utf8"))
    skip = {"mapview", "map_borders", "map_provinces", "map_cities", "map_resources", "map_rails", "flags", "world_topo", "provinces"}
    scripts = [(app / name).read_bytes() for name in files if Path(name).stem not in skip]
    assert len(scripts) >= 20
    (root / "simulation_rules.js.gz").write_bytes(gzip.compress(b"\n;\n".join(scripts), mtime=0))


if __name__ == "__main__":
    build()
