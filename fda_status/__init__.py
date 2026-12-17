"""Deterministic scripts behind the FDA monthly status report agent.

Scripts do parsing, schema checks, date math, merges and rendering.
The model (via Claude Code skills) does reading, judging sameness,
summarizing and writing. See CLAUDE.md.
"""

__version__ = "0.1.0"
