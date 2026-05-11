#!/usr/bin/env python3
"""EvoMap data collector — samples 土龙 health and behavior metrics.
Writes a timestamped snapshot to memory/evo-snapshots.json.
Usage: python evo-check.py [--json] [--output PATH]
"""

import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path

# Config
GATEWAY_URL = "http://127.0.0.1:18789"
OPENCLAW_HOME = Path(os.environ.get("OPENCLAW_HOME", os.path.expandvars(r"C:\Users\Rus\.openclaw")))
SESSIONS_DIR = OPENCLAW_HOME / "agents" / "main" / "sessions"
SESSIONS_FILE = SESSIONS_DIR / "sessions.json"
MEMORY_DIR = OPENCLAW_HOME / "workspace" / "memory"
SNAPSHOT_FILE = MEMORY_DIR / "evo-snapshots.json"
BROWSER_PROFILE = "openclaw"
TZ_LOCAL = timezone(timedelta(hours=8))  # CST

# Baseline
BASELINE_TOKEN_WARN = 80_000
BASELINE_TOKEN_DANGER = 150_000
BASELINE_BAK_WARN = 30
BASELINE_BAK_DANGER = 50
BASELINE_SESSION_MAX = 2


def run(cmd, timeout=15):
    """Run a command, return (rc, stdout, stderr)."""
    try:
        p = subprocess.run(
            cmd, capture_output=True, text=True, timeout=timeout, shell=True,
            encoding="utf-8", errors="replace"
        )
        return p.returncode, p.stdout.strip(), p.stderr.strip()
    except subprocess.TimeoutExpired:
        return -1, "", f"timeout ({timeout}s)"
    except Exception as e:
        return -1, "", str(e)


def ts():
    return datetime.now(TZ_LOCAL).isoformat(timespec="seconds")


# ---- Collectors ----

def check_gateway():
    """Gateway health + latency."""
    t0 = time.time()
    rc, out, err = run(f'curl -s --max-time 10 {GATEWAY_URL}/health')
    latency_ms = int((time.time() - t0) * 1000)
    if rc == 0:
        try:
            data = json.loads(out)
            ok = data.get("ok") and data.get("status") == "live"
        except json.JSONDecodeError:
            ok = False
    else:
        ok = False
    return {"ok": ok, "latency_ms": latency_ms, "raw": out[:200] if not ok else ""}


def check_status():
    """Parse 'openclaw status' for key fields."""
    rc, out, err = run("openclaw status", timeout=20)
    result = {"raw": out[:2000], "feishu_ok": False, "gateway_running": False,
              "sessions_count": 0, "active_sessions": 0, "model": "unknown"}
    if rc != 0:
        return result
    result["gateway_running"] = "running" in out.lower() and "gateway" in out.lower()
    result["feishu_ok"] = "feishu" in out.lower() and ("ok" in out.lower() or "online" in out.lower())
    # Count sessions
    if "Sessions" in out:
        result["sessions_count"] = out.count("session")
    # Model
    for line in out.splitlines():
        if "Model" in line or "model" in line.lower():
            result["model"] = line.strip()
            break
    return result


def check_sessions():
    """Read sessions.json for token usage and status."""
    result = {"total_sessions": 0, "failed": 0, "aborted": 0, "pending_delivery": 0,
              "max_tokens": 0, "sessions_detail": []}
    try:
        if not SESSIONS_FILE.exists():
            return result
        data = json.loads(SESSIONS_FILE.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            sessions = list(data.values()) if not any(isinstance(v, dict) and "id" in v for v in data.values()) else list(data.values())
        elif isinstance(data, list):
            sessions = data
        else:
            sessions = []
        result["total_sessions"] = len(sessions)
        for s in sessions:
            if not isinstance(s, dict):
                continue
            detail = {}
            status = s.get("status", "")
            if status == "failed":
                result["failed"] += 1
            if s.get("abortedLastRun"):
                result["aborted"] += 1
            if s.get("pendingFinalDelivery"):
                result["pending_delivery"] += 1
            tokens = s.get("totalTokens") or s.get("inputTokens") or 0
            if tokens > result["max_tokens"]:
                result["max_tokens"] = tokens
            detail["tokens"] = tokens
            detail["status"] = status
            result["sessions_detail"].append(detail)
    except (json.JSONDecodeError, OSError) as e:
        result["error"] = str(e)
    return result


def count_bak_files():
    """Count .bak-* files in sessions directory."""
    try:
        files = list(SESSIONS_DIR.glob("*.bak-*"))
        return len(files)
    except Exception:
        return -1


def check_browser():
    """Verify browser chain: doctor → start → tabs."""
    result = {"doctor_ok": False, "start_ok": False, "tabs_ok": False, "tabs_count": 0}
    rc, out, _ = run(f"openclaw browser --browser-profile {BROWSER_PROFILE} doctor", timeout=10)
    result["doctor_ok"] = "ok" in out.lower() if rc == 0 else False
    rc, out, _ = run(f"openclaw browser --browser-profile {BROWSER_PROFILE} tabs", timeout=10)
    if rc == 0:
        result["tabs_ok"] = True
        result["tabs_count"] = out.count("id")
    return result


def sample_session_jsonl():
    """Sample recent turns from the latest session JSONL for behavior signals."""
    result = {"correction_count": 0, "parallel_turns": 0, "total_turns_sampled": 0,
              "role_trigger_hits": 0}
    try:
        jsonl_files = sorted(SESSIONS_DIR.glob("*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)
        if not jsonl_files:
            return result
        latest = jsonl_files[0]
        lines = latest.read_text(encoding="utf-8", errors="ignore").splitlines()[-50:]
        for line in lines:
            try:
                msg = json.loads(line)
                text = json.dumps(msg, ensure_ascii=False).lower()
            except json.JSONDecodeError:
                continue
            result["total_turns_sampled"] += 1
            # User corrections
            for kw in ["不对", "不要", "重做", "错了", "不是", "错误"]:
                if kw in text:
                    result["correction_count"] += 1
                    break
            # Role triggers: check if agent referenced ROLES files
            for kw in ["roles/", "overseas-expert", "design-master", "site-curator", "social-media-ops"]:
                if kw in text:
                    result["role_trigger_hits"] += 1
                    break
    except (OSError, json.JSONDecodeError):
        pass
    return result


def compute_health_score(metrics):
    """Score 0-100 across 4 dimensions."""
    scores = {"system": 25, "context": 25, "behavior": 25, "resource": 25}

    # System: gateway + feishu + browser + mcp
    if not metrics["gateway"]["ok"]:
        scores["system"] -= 15
    if metrics["gateway"]["latency_ms"] > 2000:
        scores["system"] -= 5
    if not metrics["status"]["feishu_ok"]:
        scores["system"] -= 5
    if not metrics["browser"]["doctor_ok"]:
        scores["system"] -= 3

    # Context: token usage + compaction
    max_tokens = metrics["sessions"].get("max_tokens", 0)
    if max_tokens > BASELINE_TOKEN_DANGER:
        scores["context"] -= 15
    elif max_tokens > BASELINE_TOKEN_WARN:
        scores["context"] -= 8
    if metrics["sessions"]["failed"] > 0:
        scores["context"] -= 5
    if metrics["sessions"]["aborted"] > 0:
        scores["context"] -= 3

    # Behavior: corrections + role triggers
    corrections = metrics["behavior"]["correction_count"]
    if corrections > 3:
        scores["behavior"] -= 12
    elif corrections > 1:
        scores["behavior"] -= 5
    if metrics["behavior"]["total_turns_sampled"] > 0:
        hit_rate = metrics["behavior"]["role_trigger_hits"] / max(metrics["behavior"]["total_turns_sampled"], 1)
        if hit_rate < 0.3:
            scores["behavior"] -= 5

    # Resource: sessions + bak files
    if metrics["sessions"]["total_sessions"] > BASELINE_SESSION_MAX:
        scores["resource"] -= 10
    if metrics["bak_count"] > BASELINE_BAK_DANGER:
        scores["resource"] -= 10
    elif metrics["bak_count"] > BASELINE_BAK_WARN:
        scores["resource"] -= 5

    return {
        "total": max(0, sum(scores.values())),
        "system": max(0, scores["system"]),
        "context": max(0, scores["context"]),
        "behavior": max(0, scores["behavior"]),
        "resource": max(0, scores["resource"]),
    }


# ---- Main ----

def collect():
    print("[EvoMap] Collecting metrics...", file=sys.stderr)
    metrics = {
        "ts": ts(),
        "gateway": check_gateway(),
        "status": check_status(),
        "sessions": check_sessions(),
        "bak_count": count_bak_files(),
        "browser": check_browser(),
        "behavior": sample_session_jsonl(),
    }
    metrics["score"] = compute_health_score(metrics)
    print(f"[EvoMap] Score: {metrics['score']['total']}/100", file=sys.stderr)
    return metrics


def save(metrics, path=None):
    target = Path(path) if path else SNAPSHOT_FILE
    target.parent.mkdir(parents=True, exist_ok=True)

    # Load existing snapshots, append new one
    existing = []
    if target.exists():
        try:
            existing = json.loads(target.read_text(encoding="utf-8"))
            if not isinstance(existing, list):
                existing = []
        except (json.JSONDecodeError, OSError):
            existing = []

    existing.append(metrics)

    # Keep last 90 days
    if len(existing) > 90:
        existing = existing[-90:]

    target.write_text(json.dumps(existing, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[EvoMap] Snapshot saved → {target} ({len(existing)} total)", file=sys.stderr)


def main():
    json_flag = "--json" in sys.argv
    output_path = None
    for i, a in enumerate(sys.argv):
        if a == "--output" and i + 1 < len(sys.argv):
            output_path = sys.argv[i + 1]

    try:
        metrics = collect()
        save(metrics, path=output_path)
        if json_flag:
            print(json.dumps(metrics, ensure_ascii=False, indent=2))
        else:
            s = metrics["score"]
            print(f"\nEvoMap 快照 — {metrics['ts']}")
            print(f"健康评分: {s['total']}/100 (系统:{s['system']}/25 上下文:{s['context']}/25 行为:{s['behavior']}/25 资源:{s['resource']}/25)")
            print(f"Gateway: {'OK' if metrics['gateway']['ok'] else 'DOWN'} ({metrics['gateway']['latency_ms']}ms)")
            print(f"飞书: {'OK' if metrics['status']['feishu_ok'] else '检查'}")
            print(f"Sessions: {metrics['sessions']['total_sessions']}, max tokens: {metrics['sessions']['max_tokens']}")
            print(f".bak: {metrics['bak_count']}")
            print(f"Browser: {'OK' if metrics['browser']['doctor_ok'] else '检查'}")
            print(f"用户纠正: {metrics['behavior']['correction_count']}")
    except Exception as e:
        print(f"[EvoMap] ERROR: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
