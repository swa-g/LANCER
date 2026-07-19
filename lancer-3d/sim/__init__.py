"""Qt-free simulation core (PLAN.md Phase 0). Never import PyQt6 or create a
Panda3D ShowBase from anything under this package — it must stay importable
and runnable headless (training subprocess, `python -m sim.smoke`)."""
