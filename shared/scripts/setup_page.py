#!/usr/bin/env python3
# Copyright 2026 Anthropic, PBC
# SPDX-License-Identifier: Apache-2.0
"""The setup page: the company setup kept as a private page in the user's
Claude account, so a new task finds it with no folder connected. See
shared/state-location.md ("The setup page").

The page carries the config file byte for byte (`setup/pe-config.txt`; pages
saved by an older version hold `setup/pe-config.yaml`) and a
readable view of it (the onboarding details, in plain words). Claude publishes
and reads the page with the artifact tools (`Artifact`, or
`mcp__claude-artifacts__*` in Cowork); this script only builds and checks
files, so every figure still comes from a real file on disk.

  render  --config <pe-config.yaml> --out <dir>
      Writes <dir>/index.html and <dir>/setup/pe-config.txt. Prints the
      publish arguments as JSON: {title, file_path, files, sha256}.
  install --from <file read from the page> [--portco NAME]
      Checks the file is a company setup, then copies it to the company's
      config path (pe_common.py setup), keeping the old copy in history/
      when it differs, but only when the page was written after the local
      copy (meta.written_at). A newer local copy is kept; a tie or a missing
      time is a conflict. Prints {config_path, portco, sha256, changed,
      persistent, kept, next?, conflict?}.
  saved   --from <file read back after publishing> --sha256 <from render> --title T
      Prints {ok, line}: the saved line when the read-back matches, else the
      not-saved line.

`--selftest` runs the checks below.
"""

import argparse
import datetime
import hashlib
import html
import json
import os
import pathlib
import re
import shutil
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent.parent / "skills" / "onboard-portco" / "scripts"))

import pe_common as pc  # noqa: E402
import validate_handoff as vh  # noqa: E402
import setup_card as sc  # noqa: E402

TITLE_PREFIX = "PE setup: "
DATA_PATH = "setup/pe-config.txt"     # .txt is served as text by its name alone; the bytes are the YAML file
LEGACY_PATH = "setup/pe-config.yaml"  # older pages; read when DATA_PATH is absent
NOT_SAVED_LINE = ("Not saved to your setup page: the copy read back did not match. "
                  "Your setup is unchanged there; ask me to save it again.")


class SetupPageError(Exception):
    pass


def title_for(portco):
    return TITLE_PREFIX + (portco or "unnamed company")


def _sha(path):
    return hashlib.sha256(pathlib.Path(path).read_bytes()).hexdigest()


def read_setup(path):
    """The config as a dict, or SetupPageError when it is not a company setup."""
    try:
        cfg = vh.load_yaml(pathlib.Path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, vh.InputError) as e:
        raise SetupPageError("the file could not be read as a company setup (%s)" % e)
    if not isinstance(cfg, dict) or cfg.get("contract") != "onboarding-config":
        raise SetupPageError("the file is not a company setup saved by onboarding")
    portco = (cfg.get("meta") or {}).get("portco")
    if not portco:
        raise SetupPageError("the setup names no company")
    return cfg


# --- the readable view -------------------------------------------------------

def _inline(text):
    out = html.escape(text, quote=False)
    return re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", out)


def details_html(md):
    """The onboarding details (headings, bold section lines, two list levels)
    as HTML panels."""
    out, depth, open_panel = [], 0, False

    def close_lists(to):
        nonlocal depth
        while depth > to:
            out.append("</ul>")
            depth -= 1

    for line in md.splitlines():
        if not line.strip():
            continue
        if line.startswith("### "):
            continue                       # the page has its own heading
        m = re.match(r"^\*\*(.+)\*\*$", line.strip())
        if m:
            close_lists(0)
            if open_panel:
                out.append("</section>")
            out.append('<section class="panel"><h2>%s</h2>' % html.escape(m.group(1)))
            open_panel = True
            continue
        m = re.match(r"^( *)- (.*)$", line)
        if m:
            level = 1 if len(m.group(1)) < 2 or depth == 0 else 2
            if level > depth:
                out.append("<ul>")
                depth = level
            close_lists(level)
            out.append("<li>%s</li>" % _inline(m.group(2)))
            continue
        close_lists(0)
        out.append("<p>%s</p>" % _inline(line.strip()))
    close_lists(0)
    if open_panel:
        out.append("</section>")
    return "\n".join(out)


PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<style>
:root {{ --bg:#fafaf8; --panel:#ffffff; --fg:#1d1d1b; --muted:#66645f; --line:#e2e0da; }}
@media (prefers-color-scheme: dark) {{ :root:not([data-theme="light"]) {{
  --bg:#1a1a18; --panel:#22221f; --fg:#ecebe6; --muted:#a19e97; --line:#3a3934; }} }}
:root[data-theme="dark"] {{ --bg:#1a1a18; --panel:#22221f; --fg:#ecebe6; --muted:#a19e97; --line:#3a3934; }}
body {{ background:var(--bg); color:var(--fg); margin:0; padding:32px 16px;
  font:15px/1.55 system-ui, -apple-system, "Segoe UI", sans-serif; }}
main {{ max-width:900px; margin:0 auto; }}
h1 {{ font-size:24px; margin:0 0 4px; }}
.sub {{ color:var(--muted); margin:0 0 24px; }}
.panel {{ background:var(--panel); border:1px solid var(--line); border-radius:6px;
  padding:16px 20px; margin:0 0 16px; overflow-wrap:anywhere; }}
h2 {{ font-size:16px; margin:0 0 8px; }}
ul {{ margin:4px 0; padding-left:20px; }}
li {{ margin:2px 0; }}
p {{ margin:4px 0; }}
</style>
</head>
<body>
<main>
<h1>{company}</h1>
<p class="sub">The setup Claude reads at the start of every PE task. Saved {saved}.
To change it, ask Claude (for example "the credit agreement was amended"); edits made on
this page are not read.</p>
{body}
</main>
</body>
</html>
"""


def _saved_words(cfg):
    when = (cfg.get("meta") or {}).get("written_at")
    try:
        d = datetime.datetime.fromisoformat(str(when).replace("Z", "+00:00"))
        return "%d %s %d" % (d.day, pc._MONTHS[d.month - 1], d.year)
    except (TypeError, ValueError):
        return "date not recorded"


def render(config, out):
    cfg = read_setup(config)
    company = cfg["meta"]["portco"]
    out = pathlib.Path(out)
    (out / "setup").mkdir(parents=True, exist_ok=True)
    shutil.copyfile(config, out / DATA_PATH)
    title = title_for(company)
    page = PAGE.format(title=html.escape(title), company=html.escape(company),
                       saved=_saved_words(cfg), body=details_html(sc.render_details(cfg)))
    (out / "index.html").write_text(page, encoding="utf-8")
    return {"title": title, "file_path": str(out / "index.html"),
            "files": {DATA_PATH: str(out / DATA_PATH)},
            "sha256": _sha(out / DATA_PATH)}


# --- bringing the page's copy into the task ----------------------------------

def install(src, portco=None, cwd=None):
    cfg = read_setup(src)
    company = cfg["meta"]["portco"]
    if portco and pc.company_slug(portco) != pc.company_slug(company):
        raise SetupPageError("the page holds %s's setup, not %s's" % (company, portco))
    s = pc.setup(portco=company, cwd=cwd)
    dest = pathlib.Path(s["config_path"])
    changed = not dest.is_file() or _sha(dest) != _sha(src)
    if changed and dest.is_file():
        # Never let an older page replace a newer local save (a folder-only
        # save, or a page publish that failed). Compare when each was written.
        page_at, local_at = _written_at(cfg), _written_at(_read_or_none(dest))
        if page_at is None or local_at is None or local_at >= page_at:
            base = {"config_path": str(dest), "portco": company, "sha256": _sha(dest),
                    "changed": False, "persistent": s["persistent"]}
            if local_at is not None and (page_at is None or local_at > page_at):
                base.update(kept="local", next=LOCAL_NEWER)
            else:
                base.update(kept="local", conflict=True, next=CONFLICT % (str(dest), str(src)))
            return base
    if changed:
        pc.keep_history(dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".tmp-", dir=str(dest.parent))
        os.close(fd)
        shutil.copyfile(src, tmp)
        os.replace(tmp, dest)
        if s["store"] == "connected_folder" and dest.parent.parent.parent.name == "companies":
            pc.register_company(dest.parent.parent.parent.parent, company)
    if _sha(dest) != _sha(src):
        raise SetupPageError("the copy in this task does not match the page")
    return {"config_path": str(dest), "portco": company, "sha256": _sha(dest),
            "changed": changed, "persistent": s["persistent"], "kept": "page"}


LOCAL_NEWER = ("The copy in this task was saved after the setup page, so it is kept and the page is "
               "older. Use config_path, and update the page from it now, as in after_any_change. "
               "Tell the user once: \"Your setup page was older than the setup saved here; "
               "the page is being updated.\"")
CONFLICT = ("The setup page and the copy in this task differ and neither is clearly newer. Nothing "
            "was replaced: config_path (%s) is unchanged and the page's copy is at %s. Tell the "
            "user in plain words which settings differ, ask which to keep, and do not update the "
            "page until they answer.")


def _read_or_none(path):
    try:
        return read_setup(path)
    except SetupPageError:
        return None


def _written_at(cfg):
    """meta.written_at as an aware datetime, or None when missing or unreadable."""
    when = ((cfg or {}).get("meta") or {}).get("written_at")
    try:
        d = datetime.datetime.fromisoformat(str(when).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return d if d.tzinfo else d.replace(tzinfo=datetime.timezone.utc)


def saved(src, sha256, title, when=None):
    if not pathlib.Path(src).is_file() or _sha(src) != sha256:
        return {"ok": False, "line": NOT_SAVED_LINE}
    when = when or datetime.datetime.now().astimezone()
    stamp = "%d %s %d %02d:%02d" % (when.day, pc._MONTHS[when.month - 1], when.year,
                                    when.hour, when.minute)
    return {"ok": True, "line": "Saved to your setup page in Claude (%s), %s." % (title, stamp)}


# --- selftest ----------------------------------------------------------------

def _selftest():
    with tempfile.TemporaryDirectory() as t:
        t = pathlib.Path(t)
        values = sc._sample()
        cfg_path = t / "pe-config.yaml"
        cfg_path.write_text(sc.to_yaml(sc.full_config(values)), encoding="utf-8")
        company = values["meta"]["portco"]

        # 1. render: the data file is the config byte for byte; the page reads in plain words
        r = render(cfg_path, t / "page")
        assert r["title"] == "PE setup: " + company, r
        assert r["sha256"] == _sha(cfg_path), r
        assert r["files"] == {DATA_PATH: str(t / "page" / DATA_PATH)}, r   # a plain path: no contentType needed
        page = (t / "page" / "index.html").read_text(encoding="utf-8")
        assert "<title>PE setup: %s</title>" % company in page
        assert '<section class="panel"><h2>' in page and "Not set yet" in page, page[:400]
        assert "portco.days_to_close_target" not in page   # plain words, never field paths
        assert "<script" not in page

        # 2. install into the plugin data folder: a new copy, then the same copy again
        data = t / "data"
        data.mkdir()
        old_env = os.environ.get("CLAUDE_PLUGIN_DATA")
        os.environ["CLAUDE_PLUGIN_DATA"] = str(data)
        try:
            i1 = install(t / "page" / DATA_PATH, cwd=t)
            assert i1["changed"] and i1["portco"] == company and i1["persistent"], i1
            assert _sha(i1["config_path"]) == r["sha256"]
            i2 = install(t / "page" / DATA_PATH, cwd=t)
            assert not i2["changed"] and not (data / "history").exists(), i2

            # 3. a newer page replaces the local copy; the old copy goes to history
            base_text = cfg_path.read_text(encoding="utf-8")
            assert "written_at" in base_text, "sample config has no meta.written_at"

            def at(stamp, extra=""):
                f = t / ("page-%s.yaml" % len(list(t.iterdir())))
                f.write_text(re.sub(r'written_at: .*', 'written_at: "%s"' % stamp, base_text, count=1)
                             + extra, encoding="utf-8")
                return f
            local = pathlib.Path(i1["config_path"])
            local.write_text(at("2026-11-01T10:00:00+00:00").read_text(encoding="utf-8"), encoding="utf-8")
            newer = at("2026-11-02T10:00:00+00:00", "# amended\n")
            i3 = install(newer, cwd=t)
            assert i3["changed"] and i3["kept"] == "page" and _sha(local) == _sha(newer), i3
            hist = len(list((data / "history").iterdir()))

            # 3b. an older page never replaces a newer local save (EUR reverted to USD)
            older = at("2026-11-01T09:00:00+00:00", "# stale page\n")
            i3b = install(older, cwd=t)
            assert not i3b["changed"] and i3b["kept"] == "local" and "conflict" not in i3b, i3b
            assert _sha(local) == _sha(newer) and len(list((data / "history").iterdir())) == hist

            # 3c. same time, different content: a conflict, nothing replaced
            same = at("2026-11-02T10:00:00+00:00", "# edited elsewhere\n")
            i3c = install(same, cwd=t)
            assert i3c["conflict"] and not i3c["changed"] and _sha(local) == _sha(newer), i3c

            # 4. refusals: another company's page, and a file that is not a setup
            for bad, kw in ((newer, {"portco": "Other Co"}), (t / "page" / "index.html", {})):
                try:
                    install(bad, cwd=t, **kw)
                    raise AssertionError("install accepted %s" % bad)
                except SetupPageError:
                    pass
        finally:
            if old_env is None:
                os.environ.pop("CLAUDE_PLUGIN_DATA", None)
            else:
                os.environ["CLAUDE_PLUGIN_DATA"] = old_env

        # 5. the saved line only for a read-back that matches
        when = datetime.datetime(2026, 11, 5, 14, 5)
        ok = saved(t / "page" / DATA_PATH, r["sha256"], r["title"], when)
        assert ok == {"ok": True, "line": "Saved to your setup page in Claude (PE setup: %s), "
                      "5 Nov 2026 14:05." % company}, ok
        bad = saved(newer, r["sha256"], r["title"], when)
        assert bad == {"ok": False, "line": NOT_SAVED_LINE}, bad
    print("setup_page selftest: ok")
    return 0


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if "--selftest" in argv:
        return _selftest()
    p = argparse.ArgumentParser(prog="setup_page.py")
    p.add_argument("command", choices=["render", "install", "saved"])
    p.add_argument("--config")
    p.add_argument("--out")
    p.add_argument("--from", dest="src")
    p.add_argument("--portco")
    p.add_argument("--sha256")
    p.add_argument("--title")
    a = p.parse_args(argv)
    try:
        if a.command == "render":
            res = render(a.config, a.out)
        elif a.command == "install":
            res = install(a.src, a.portco)
            res["after_any_change"] = (
                "This setup came from the setup page. Whenever config_path is changed later in this "
                "conversation (a value the user gave, a reconfigure), update the page as part of the "
                "same save, without asking again: after pe_common.py stamp, run python3 \"%s\" render --config <config_path> "
                "--out <a working folder>; read the page itself with the artifact tools (the Artifact tool's read with url "
                "only, or Cowork's read artifact; reading the file does not count) in a step before the publish; publish to "
                "this page's url, using the file_path and files it printed (the page is rebuilt from "
                "the file on purpose, so a refusal that says the content leaves out the live page's "
                "text is answered by publishing the same files again once); then read %s back from the page and "
                "run the same script's saved command (--from <that file> --sha256 <render's sha256> "
                "--title <render's title>), and show its line word for word after the folder's saved "
                "line." % (pathlib.Path(__file__).resolve(), DATA_PATH))
        else:
            res = saved(a.src, a.sha256, a.title)
    except (SetupPageError, OSError, TypeError) as e:
        sys.stdout.write(json.dumps({"error": str(e)}) + "\n")
        return 2
    sys.stdout.write(json.dumps(res, ensure_ascii=False) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
