"""Pocket Producer agent pipeline.

- Producer calls Memory as an AgentTool in the full workflow. Eligible new
  recordings can run one structured turn per agent with preloaded evidence.
- Tagging is not an agent: the capture flow calls Gemini directly
  (api/pipeline/tagging.py) to keep ingest latency down.
"""

from ._runner import group_fragment_with_agents  # noqa: F401
from .memory import memory_agent  # noqa: F401
from .producer import producer_agent  # noqa: F401
