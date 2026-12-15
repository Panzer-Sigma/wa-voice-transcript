"""The gate hook must register well inside Hermes' plugin load budget.

Hermes ignores every hook a plugin registers after its 10 s load timeout. For this plugin that
means the gate is silently missing and WhatsApp DMs reach the agent (it failed open once, when
register() ran an npm-backed subprocess before registering). Budget: 2 s, measured cold.
"""
from __future__ import annotations

import importlib.util
import sys
import time
from pathlib import Path

PLUGIN = Path(__file__).resolve().parent.parent
BUDGET_S = 2.0
# Run from HERMES_HOME/hermes-agent, like the gateway, so register() can reach Hermes modules and the
# slow paths (node subprocesses) really run instead of failing fast on an ImportError.
sys.path.insert(0, ".")


class _Ctx:
    def __init__(self):
        self.hooks = {}

    def get_config(self, key, default=None):
        return default

    def register_hook(self, name, fn):
        self.hooks[name] = fn


def main() -> int:
    spec = importlib.util.spec_from_file_location(
        "wavt_load_budget", PLUGIN / "__init__.py", submodule_search_locations=[str(PLUGIN)])
    module = importlib.util.module_from_spec(spec)
    sys.modules["wavt_load_budget"] = module
    spec.loader.exec_module(module)
    # Cold gateway boot made the bridge patcher take ~12 s (node start under disk contention).
    # Reproduce that deterministically: if register() waits on maintenance, it blows the budget.
    import wavt_load_budget.bridge_patches as bridge_patches
    bridge_patches.ensure_bridge_patches = lambda: time.sleep(15) or True
    t0 = time.perf_counter()
    ctx = _Ctx()
    module.register(ctx)
    took = time.perf_counter() - t0
    ok = "pre_gateway_dispatch" in ctx.hooks and took < BUDGET_S
    print(f"{'PASS' if ok else 'FAIL'}  gate registered in {took:.2f}s (budget {BUDGET_S}s, Hermes limit 10s)"
          f" hooks={sorted(ctx.hooks)}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
