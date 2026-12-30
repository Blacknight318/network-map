from __future__ import annotations

import html
import re
from pathlib import Path


def safe_slug(value: str) -> str:
    result = re.sub(r"[^A-Za-z0-9._-]+", "-", value).strip(".-")
    return result or "unknown-device"


def hostname_from_show_version(text: str, fallback: str) -> str:
    match = re.search(r"^\s*(\S+)\s+uptime is\s+", text, re.MULTILINE | re.IGNORECASE)
    return match.group(1) if match else fallback


def render_report(*, management_ip: str, hostname: str, show_version: str, show_tech: str = '', run_id: str, commands=None) -> str:
    if commands is None:
        commands = [('show version', show_version), ('show tech-support', show_tech)]
    header = f"# {hostname}\n\n- **Management IP:** `{management_ip}`\n- **Run:** `{run_id}`\n- **Collection:** read-only SSH\n\n"
    return header + ''.join(f"## {name.capitalize()}\n\n```text\n{text.rstrip()}\n```\n\n" for name, text in commands)


def markdown_to_safe_html(markdown: str) -> str:
    """Small, safe display subset; all source content is escaped before formatting."""
    lines = markdown.splitlines()
    output: list[str] = []
    in_code = False
    code: list[str] = []
    for line in lines:
        if line.startswith("```"):
            if in_code:
                output.append("<pre><code>" + html.escape("\n".join(code)) + "</code></pre>")
                code = []
            in_code = not in_code
            continue
        if in_code:
            code.append(line)
        elif line.startswith("# "):
            output.append("<h1>" + html.escape(line[2:]) + "</h1>")
        elif line.startswith("## "):
            output.append("<h2>" + html.escape(line[3:]) + "</h2>")
        elif line.startswith("- "):
            output.append("<p>• " + html.escape(line[2:]) + "</p>")
        elif line.strip():
            output.append("<p>" + html.escape(line) + "</p>")
    if in_code:
        output.append("<pre><code>" + html.escape("\n".join(code)) + "</code></pre>")
    return "\n".join(output)


def report_path(reports_dir: Path, node_id: str) -> Path:
    if not node_id or safe_slug(node_id) != node_id:
        raise ValueError("invalid report identifier")
    # Anchor the reports directory to its run, not to its own resolved target:
    # otherwise a reports/ symlink can make an outside directory look trusted.
    try:
        run_root = reports_dir.parent.resolve()
        reports_root = reports_dir.resolve()
        candidate = (reports_dir / f"{node_id}.md").resolve()
    except (OSError, RuntimeError) as exc:
        raise ValueError("invalid report path") from exc
    if reports_root.parent != run_root or candidate.parent != reports_root:
        raise ValueError("invalid report path")
    return candidate
