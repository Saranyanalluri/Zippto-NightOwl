"""Offline local rendering helpers for trusted Plotly figures."""

import base64
import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from plotly.io import to_json


def browser_path():
    candidates = [Path(value) for value in (
        os.environ.get("CHROME_PATH", ""),
        shutil.which("chrome") or "", shutil.which("chromium") or "", shutil.which("msedge") or "",
        "C:/Program Files/Google/Chrome/Application/chrome.exe",
        "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
    ) if value]
    return next((path for path in candidates if path.is_file()), None)


def render_pngs(charts, destination, javascript):
    """Render via local Chromium and Plotly.toImage, with Kaleido optional."""
    browser = browser_path()
    if browser is None:
        return set(), "Static export unavailable because a local Chromium renderer was not found."
    payload = [{"slug": item.slug, "figure": json.loads(to_json(item.figure, remove_uids=True))} for item in charts]
    # Chromium receives only locally generated trusted charts. The network
    # remains disabled and the temporary profile is confined to this render.
    with TemporaryDirectory(prefix=".p9-render-", dir=destination) as folder:
        work = Path(folder)
        (work / "plotly.min.js").write_text(javascript, encoding="utf-8")
        page = work / "render.html"
        page.write_text(
            """<!doctype html><html><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="connect-src 'none'">
<script src="plotly.min.js"></script></head><body><div id="chart"></div><script>
const inputs = """ + json.dumps(payload, ensure_ascii=False).replace("</", "<\\/") + """;
(async () => {
  for (const entry of inputs) {
    const el = document.getElementById('chart');
    const layout = {...entry.figure.layout, autosize: false, width: 1120};
    await Plotly.newPlot(el, entry.figure.data, layout, {displayModeBar: false, responsive: false});
    const result = await Plotly.toImage(el, {format: 'png', width: 1120, height: layout.height, scale: 2});
    const record = document.createElement('pre');
    record.id = 'export-' + entry.slug;
    record.textContent = result.split(',')[1];
    document.body.appendChild(record);
    Plotly.purge(el);
  }
})().catch(error => { document.body.append(String(error)); });
</script></body></html>""", encoding="utf-8",
        )
        command = [
            str(browser), "--headless", "--no-sandbox", "--disable-gpu", "--disable-background-networking",
            "--disable-component-update", "--disable-sync", "--no-first-run", "--no-default-browser-check",
            "--host-resolver-rules=MAP * ~NOTFOUND", f"--user-data-dir={work / 'profile'}",
            "--dump-dom", "--virtual-time-budget=35000", page.as_uri(),
        ]
        try:
            process = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=50,
                                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), check=False)
        except (OSError, subprocess.TimeoutExpired):
            return set(), "Static rendering failed locally. All HTML exports remain available."
        if process.returncode:
            return set(), "Local Chromium could not render the static files. All HTML exports remain available."
        rendered = set()
        for slug, content in re.findall(rb'<pre id="export-([a-z0-9-]+)">([A-Za-z0-9+/=]+)</pre>', process.stdout):
            data = base64.b64decode(content, validate=True)
            slug = slug.decode("ascii")
            if slug in {chart.slug for chart in charts} and data.startswith(b"\x89PNG\r\n\x1a\n"):
                (destination / f"{slug}.png").write_bytes(data)
                rendered.add(slug)
    if len(rendered) == len(charts):
        note = "PNG exports use local Chromium and Plotly at 2× resolution. Kaleido was not required."
    else:
        note = f"Local Chromium rendered {len(rendered)} of {len(charts)} requested PNGs. All HTML exports remain functional."
    return rendered, note
