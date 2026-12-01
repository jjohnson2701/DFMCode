#!/usr/bin/env python3
# ABOUTME: Turn a dfm_images.py output folder into a self-contained review bundle: viewer, group menu, JS sidecars for file://
# ABOUTME: double-click use, imagery attribution, launchers and README; optionally zipped.
"""Build the review bundle.

    python dfm_bundle.py RENDER_DIR [--title "SWOT validation gauges"] [--project swot_val_gauges]
                         [--overrides decisions.csv] [--descriptions groups.json] [--zip OUT.zip]

RENDER_DIR is the folder dfm_images.py wrote (one sub-folder per group with manifest.json and JPGs). Written into RENDER_DIR:
review.html, index.html, config.js, <group>/manifest.js, overrides.csv/.js (if given), ATTRIBUTION.txt, README.txt and launchers.
--project keys the reviewers' browser storage: use a different name for each review so decisions never mix.
"""
from __future__ import annotations

import argparse
import collections
import glob
import html
import json
import os
import shutil
import zipfile

from dfm_common import SOURCES

HERE = os.path.dirname(os.path.abspath(__file__))
VIEWER = os.path.join(HERE, "review.html")

README = """{title}
{rule}

SAVING YOUR DECISIONS: EXPORT CSV / IMPORT CSV
  The viewer saves your decisions only in the browser you review in. Click "Export CSV" in the viewer to save them to
  a file. Export now and then as you go, and again when you finish. The badge next to the button counts the decisions
  that are not in an exported file yet. It shows "N not exported" in orange or "all N exported" in green.
  A different browser, another computer, a private window, or a browser with cleared data starts with no decisions.
  Click "Import CSV" there and load your latest export to continue.

WHAT THIS IS
  A web page and one map per gauge. Each map shows the gauge as a yellow star and its paired SWORD node in red. It
  also shows the other nodes on that reach, labelled with their offsets from the paired node, +k upstream and -k
  downstream. Nearby reaches, the distance threshold as an orange ring, and the gauge and SWORD attributes complete
  the map. The page runs in a browser with nothing to install. Only the Google Maps button needs internet.

FIRST, EXTRACT THE ZIP
  Extract the zip to a folder on disk. A page opened inside an archive viewer cannot load its images.

HOW TO OPEN
  A) On your own computer, double-click open.command on macOS or open.bat on Windows, or run ./open.sh on Linux.
     You can also open index.html in a browser with File > Open File.
  B) On a remote server with no display, connect over SSH and serve the page:
       on the server:   ./serve.sh            prints "Serving ... at http://localhost:8000"
       on your laptop:  ssh -L 8000:localhost:8000 you@theserver   then browse to http://localhost:8000

REVIEWING
  y = pair     n = exclude     s = skip     w = flag the SWORD data as wrong
  Left and right arrows, or k and j, move to the previous or next station.
  "go to #" jumps to a position in the list. "view" filters the list by decision.
  "use node" is for a gauge paired to the wrong SWORD node. Enter an offset as labelled on the map, such as +3 for
               3 nodes upstream or -2 for 2 nodes downstream, or enter a SWORD node ID.
  Notes takes free text.

GOOGLE MAPS BUTTON, KEY g
  "Open gauge in Google Maps" opens a new tab with a pin on the gauge's coordinates. Switch to satellite under Layers
  to check that the gauge sits on the river it is meant to measure. Google's imagery is usually sharper and newer than
  the viewer's map, which outside the US is 10 m Sentinel-2. The button needs internet. The rest of the viewer works
  offline.

IMAGERY
  ATTRIBUTION.txt lists the imagery sources and licenses in this bundle.

WHAT'S HERE
  index.html, review.html     the viewer
  config.js                   bundle settings
  <group>/                    the map JPGs and a manifest for each review group
  overrides.*                 optional earlier decisions that the viewer loads at start
  open.sh, open.command, open.bat, serve.sh, serve.bat     scripts that open or serve the viewer
"""

OPEN_SH = r"""#!/usr/bin/env bash
# Open the review viewer in a browser.
dir="$(cd "$(dirname "$0")" && pwd)"
page="$dir/index.html"
if [ "$(uname -s)" = "Darwin" ]; then open "$page" && exit 0; fi
if command -v xdg-open >/dev/null 2>&1; then xdg-open "$page" >/dev/null 2>&1 && exit 0; fi
for b in "$BROWSER" sensible-browser firefox google-chrome google-chrome-stable chromium chromium-browser; do
  [ -z "$b" ] && continue
  command -v "${b%% *}" >/dev/null 2>&1 || continue
  "$b" "$page" >/dev/null 2>&1 &
  exit 0
done
echo "No browser found. Open this file in a browser:  $page   (headless machine: ./serve.sh)"
exit 1
"""
SERVE_SH = r"""#!/usr/bin/env bash
# Serve the viewer locally (headless / SSH-only machines).
dir="$(cd "$(dirname "$0")" && pwd)"; cd "$dir" || exit 1
port="${1:-8000}"
echo "Serving $dir at http://localhost:$port  (Ctrl-C to stop)"
echo "Over SSH:  ssh -L $port:localhost:$port <this-host>  then browse localhost:$port"
exec python3 -m http.server "$port"
"""
OPEN_BAT = '@echo off\r\nrem Open the review viewer in the default browser (Windows).\r\nstart "" "%~dp0index.html"\r\n'
SERVE_BAT = ('@echo off\r\nrem Serve the viewer locally (Windows).\r\ncd /d "%~dp0"\r\nset PORT=%1\r\nif "%PORT%"=="" set PORT=8000\r\n'
             'echo Serving %~dp0 at http://localhost:%PORT%  (Ctrl-C to stop)\r\npython -m http.server %PORT%\r\n')

INDEX = """<!doctype html>
<html lang="en"><head><meta charset="utf-8" /><title>{title}</title>
<style>
  body {{ background: #1a1a1a; color: #eee; font-family: -apple-system, "Segoe UI", Helvetica, Arial, sans-serif;
         max-width: 760px; margin: 3em auto; padding: 0 1em; }}
  h1 {{ font-weight: 500; font-size: 1.3em; }}
  a.card {{ display: block; background: #222; border: 1px solid #333; border-radius: 6px; padding: 1em 1.2em; margin: .8em 0;
           color: #eee; text-decoration: none; }}
  a.card:hover {{ background: #2a2a2a; border-color: #1f6feb; }}
  .slug {{ color: #9cc1ff; font-family: ui-monospace, Menlo, Consolas, monospace; }}
  .n {{ color: #aaa; font-size: .85em; margin-left: .5em; }}
  .desc, p.note {{ color: #999; font-size: .9em; margin-top: .3em; }}
  p.warn {{ background: #3a2f12; border: 1px solid #f0a832; color: #f5e3b8; border-radius: 6px; padding: .8em 1em;
           font-size: .92em; line-height: 1.5; }}
</style></head>
<body>
<h1>{title}</h1>
<p class="warn"><strong>The viewer saves your decisions only in this browser.</strong> Use
<strong>&#11015; Export CSV</strong> in the viewer to save them to a file. Export now and then as you go, and again
when you finish. Use <strong>Import CSV</strong> to load an exported file in another browser or on another computer.
One export covers every group below.</p>
{cards}
<p class="note">Imagery: {imagery}. See ATTRIBUTION.txt.</p>
</body></html>
"""


def merge_reports(gdir):
    """Copy basemap fields from render_report_shard*.json into manifest.json; return the manifest."""
    man = json.load(open(os.path.join(gdir, "manifest.json")))
    rep = {}
    for f in glob.glob(os.path.join(gdir, "render_report_shard*.json")):
        rep.update(json.load(open(f)))
    for e in man:
        r = rep.get(e["uid"])
        if r:
            e.update({k: v for k, v in r.items() if v is not None})
        src = SOURCES.get(e.get("basemap", ""))
        if src and not e.get("basemap_attribution"):          # reports from older runs lack the attribution text
            e["basemap_license"], e["basemap_attribution"] = src[2], src[3]
    json.dump(man, open(os.path.join(gdir, "manifest.json"), "w"), indent=1)
    with open(os.path.join(gdir, "manifest.js"), "w") as f:
        f.write("window.__MANIFEST__ = ")
        json.dump(man, f, separators=(",", ":"))
        f.write(";\n")
    return man


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("render_dir")
    ap.add_argument("--title", default="DFM-SWORD pairing review")
    ap.add_argument("--project", default="dfm_pairing", help="browser-storage key; use a new name per review")
    ap.add_argument("--overrides", help="CSV of prior decisions (uid or country+site_no, decision, ...) to seed reviewers with")
    ap.add_argument("--descriptions", help="JSON {group: description} for the menu")
    ap.add_argument("--groups", nargs="*", help="groups to include (default: every sub-folder with a manifest.json)")
    ap.add_argument("--zip", metavar="OUT.zip")
    ap.add_argument("--compress", action="store_true", help="deflate the zip (slow; JPGs barely shrink)")
    a = ap.parse_args()

    root = os.path.abspath(a.render_dir)
    groups = a.groups or sorted(d for d in os.listdir(root) if os.path.exists(os.path.join(root, d, "manifest.json")))
    desc = json.load(open(a.descriptions)) if a.descriptions else {}
    shutil.copyfile(VIEWER, os.path.join(root, "review.html"))
    manifests, lic = {}, collections.Counter()
    for g in groups:
        manifests[g] = merge_reports(os.path.join(root, g))
        lic.update(e.get("basemap_attribution", "") + " | " + e.get("basemap_license", "")
                   for e in manifests[g] if e.get("basemap_license"))
        print(f"  {g}: {len(manifests[g])} stations")
    ov = None
    if a.overrides:
        ov = open(a.overrides).read()
        open(os.path.join(root, "overrides.csv"), "w").write(ov)
        with open(os.path.join(root, "overrides.js"), "w") as f:
            f.write("window.__OVERRIDES_CSV__ = ")
            json.dump(ov, f)
            f.write(";\n")
    cfg = dict(project=a.project, title=a.title, overrides="overrides.csv")
    open(os.path.join(root, "config.js"), "w").write("window.__DFM__ = " + json.dumps(cfg) + ";\n")
    cards = "\n".join(
        f'<a class="card" href="review.html?manifest={html.escape(g)}/manifest.json"><span class="slug">{html.escape(g)}</span>'
        f'<span class="n">{len(manifests[g]):,} stations</span><div class="desc">{html.escape(desc.get(g, ""))}</div></a>'
        for g in groups)
    lic_short = ", ".join(sorted({k.split(" | ")[1] for k in lic})) or "none recorded"
    open(os.path.join(root, "index.html"), "w").write(INDEX.format(title=html.escape(a.title), cards=cards, imagery=html.escape(lic_short)))
    attrib = ["Imagery used in this bundle (number of images):", ""]
    attrib += [f"  {n:6d}  {k}" for k, n in lic.most_common()]
    attrib += ["", "Each image has an attribution stamp. Keep the stamps and this file when you share images.",
               "SWORD: Altenau et al. (2021), SWOT River Database, https://www.swordexplorer.com (cite the version used)."]
    open(os.path.join(root, "ATTRIBUTION.txt"), "w").write("\n".join(attrib) + "\n")
    readme = README.format(title=a.title, rule="=" * len(a.title))
    open(os.path.join(root, "README.txt"), "w").write(readme)
    for name, text, perm in (("open.sh", OPEN_SH, 0o755), ("open.command", OPEN_SH, 0o755), ("serve.sh", SERVE_SH, 0o755),
                             ("open.bat", OPEN_BAT, 0o644), ("serve.bat", SERVE_BAT, 0o644)):
        p = os.path.join(root, name)
        open(p, "w", newline="").write(text)
        os.chmod(p, perm)
    print(f"bundle files written in {root}")
    if not a.zip:
        return
    mode = zipfile.ZIP_DEFLATED if a.compress else zipfile.ZIP_STORED
    n = size = 0
    with zipfile.ZipFile(a.zip, "w", mode, allowZip64=True) as zf:
        for name in ("review.html", "index.html", "config.js", "README.txt", "ATTRIBUTION.txt", "open.sh", "open.command",
                     "serve.sh", "open.bat", "serve.bat") + (("overrides.csv", "overrides.js") if ov else ()):
            p = os.path.join(root, name)
            info = zipfile.ZipInfo.from_file(p, name)
            info.compress_type = mode
            with open(p, "rb") as fh:
                zf.writestr(info, fh.read())
            n += 1
        for g in groups:
            for f in ["manifest.js", "manifest.json"] + [e["image"] for e in manifests[g]]:
                p = os.path.join(root, g, f)
                if os.path.exists(p):
                    zf.write(p, f"{g}/{f}")
                    n += 1
                    size += os.path.getsize(p)
    print(f"wrote {a.zip}: {n} files, {size / 1e6:.0f} MB of data")


if __name__ == "__main__":
    main()
