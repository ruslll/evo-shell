# EvoShell (蜕壳)

Local A2A agent co-evolution toolkit. An external evolver that continuously monitors, diagnoses, and optimizes AI agents — built for the OpenClaw ecosystem.

## Why

LLM agents degrade over time. Context compaction causes amnesia, behavior drifts, and "laziness" sets in. The same model cannot reliably self-correct — it has the same blind spots.

EvoShell acts as an **external evolver** (A2A — agent-to-agent co-evolution): a separate agent that collects behavioral metrics, identifies degradation, and proposes concrete fixes.

## Architecture

```
┌───────────┐    ┌──────────┐    ┌──────────┐
│ evo-check │ →  │ diagnose │ →  │  apply   │
│ (collect) │    │ (M2/LLM) │    │ (M2/LLM) │
└───────────┘    └──────────┘    └──────────┘
     ↑                                │
     │         ┌──────────┐           │
     └──────── │ verify   │ ←─────────┘
               └──────────┘
```

## Quick Start

```bash
# Collect metrics snapshot
python evo-check.py --json

# Output goes to memory/evo-snapshots.json
# Cron: run daily at 1 AM for continuous monitoring
```

## What It Monitors

| Dimension | Metrics |
|-----------|---------|
| System Health | gateway latency, feishu channel, browser chain, MCP tools |
| Context Quality | token usage, compaction success, reserve headroom |
| Behavior Quality | role trigger accuracy, user correction rate, tool parallelism |
| Resource Efficiency | API token cost, session pile-up, backup file count |

## Scoring

Each dimension scored 0-25. Total health score 0-100.

| Range | Status |
|-------|--------|
| 85-100 | Healthy |
| 70-84 | Watch |
| 50-69 | Degraded — investigate |
| <50 | Critical — needs immediate repair |

## Integration

Designed to work with:
- **OpenClaw** agent harness (reads sessions.json, JSONL logs)
- **Claude Code** as external evolver (M2 runs diagnosis)
- **lobster-check** skill for deep repair when degraded
- Any LLM agent that exposes session state via files/API

## Cron Setup

Daily 1 AM health check:
```
0 1 * * * cd /path/to/evo-shell && python evo-check.py --json
```

Pair with a cron-triggered Claude Code prompt for automated diagnosis and repair.

## Files

- `evo-check.py` — metric collector script
- `memory/evo-snapshots.json` — time-series snapshot storage (auto-created)
- `memory/evo-recommendations.md` — diagnosis output (LLM-generated)

## Name

**EvoShell (蜕壳)** — lobsters molt their shells to grow. This toolkit helps agents shed outdated behavior patterns and evolve stronger ones.

## License

MIT
