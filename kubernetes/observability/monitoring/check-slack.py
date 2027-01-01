"""Check both Helm profiles and exercise Alertmanager routes without sending alerts."""
import base64
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

import yaml


HERE = Path(__file__).resolve().parent
SECRET = "obs-alertmanager-slack"


def render(chart, files):
    cmd = ["helm", "template", "obs-monitor", chart, "-n", "monitoring",
           "-s", "templates/alertmanager/secret.yaml",
           "-s", "templates/alertmanager/alertmanager.yaml"]
    for file in files:
        cmd.extend(["-f", str(HERE / file)])
    resources = {o["kind"]: o for o in yaml.safe_load_all(subprocess.check_output(cmd))}
    data = resources["Secret"]["data"]
    assert set(data) == {"alertmanager.yaml"}
    config = yaml.safe_load(base64.b64decode(data["alertmanager.yaml"]))
    return config, resources["Alertmanager"]["spec"]


def check_routes(path, config, enabled):
    path.write_text(yaml.safe_dump(config))
    subprocess.run(["amtool", "check-config", str(path)], check=True)
    for name in ("Probe", "Watchdog", "InfoInhibitor"):
        for severity in ("warning", "critical", "info", "other", ""):
            receiver = "null"
            if enabled and name == "Probe" and severity in ("warning", "critical"):
                receiver = "slack-" + severity
            cmd = ["amtool", "config", "routes", "test", "--config.file", str(path),
                   "--verify.receivers", receiver, "alertname=" + name]
            if severity:
                cmd.append("severity=" + severity)
            subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL)


def check_names(path, template):
    for name, expected in [
        ("KubePodCrashLooping", "KubePodCrashLooping"), ("A" * 64, "A" * 64),
        ("A" * 65, "UnknownAlert"), ("Bad\nName", "UnknownAlert"),
        ("<!channel>", "UnknownAlert"), ("https://private.invalid", "UnknownAlert"),
        ("", "UnknownAlert"),
    ]:
        labels = {"namespace": "PrivateNamespace"}
        if name:
            labels["alertname"] = name
        path.write_text(json.dumps({"groupLabels": labels, "alerts": [
            {"labels": labels, "annotations": {"summary": "PrivateSummary"}}
        ]}))
        result = subprocess.check_output(["amtool", "template", "render",
                                          "--template.glob", str(path.parent / "*.tmpl"),
                                          "--template.text", template,
                                          "--template.data", str(path)], text=True)
        assert result.rstrip("\n") == expected + " (1)"


def main(chart):
    base, base_spec = render(chart, ["values.yaml"])
    defaults = yaml.safe_load(subprocess.check_output(["helm", "show", "values", chart]))
    assert base == defaults["alertmanager"]["config"] and not base_spec.get("secrets")
    active, spec = render(chart, ["values.yaml", "slack-values.yaml"])
    assert spec == {**base_spec, "secrets": [SECRET]}
    assert active == {**base, "route": active["route"], "receivers": active["receivers"]}
    assert active["route"] == {**base["route"], "routes": active["route"]["routes"]}
    assert len(active["receivers"]) == 3
    receivers = {r["name"]: r for r in active["receivers"]}
    assert receivers["null"] == {"name": "null"}
    message = receivers["slack-warning"]["slack_configs"][0]["text"]
    for level in ("warning", "critical"):
        name = "slack-" + level
        route, = [r for r in active["route"]["routes"] if r["receiver"] == name]
        assert route["group_by"] == ["namespace", "alertname"]
        title = "Homelab " + level + " · {{ .Status }}"
        # Exact allowlist covers every configurable attachment field, including fallback.
        assert receivers[name] == {"name": name, "slack_configs": [{
            "api_url_file": f"/etc/alertmanager/secrets/{SECRET}/webhook",
            "send_resolved": True, "channel": "", "title": title, "fallback": title,
            "title_link": "", "text": message,
        }]}
    with TemporaryDirectory() as directory:
        path = Path(directory) / "alertmanager.yaml"
        check_routes(path, base, False)
        check_routes(path, active, True)
        check_names(path.with_suffix(".json"), message)
    print("PASS: default and Slack profiles, 30 routes, shared webhook file and filtered alert names")


if __name__ == "__main__":
    main(sys.argv[1])
