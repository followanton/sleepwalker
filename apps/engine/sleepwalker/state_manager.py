"""Per-thread record of the last page fetch (status, headers, redirects).

fetch_ssr_html stores the trace for the thread that ran the fetch, so the
extraction step on the same thread can read the response details without
passing them through every function.
"""

import threading
from dataclasses import dataclass, field
from typing import Any, Dict, Optional


@dataclass
class TraceData:
    """Container for trace information."""

    final_url: Optional[str] = None
    status: Optional[int] = None
    redirect_chain: list = field(default_factory=list)
    headers: Dict[str, str] = field(default_factory=dict)


class ThreadSafeStateManager:
    """Thread-local storage for the last static fetch trace."""

    def __init__(self):
        self._local = threading.local()

    def _traces(self) -> Dict[str, Optional[TraceData]]:
        if not hasattr(self._local, "traces"):
            self._local.traces = {"ssr_raw": None}
        return self._local.traces

    def set_ssr_raw_trace(self, trace_data: Dict[str, Any]) -> None:
        """Store the trace of the static fetch that just ran on this thread."""
        self._traces()["ssr_raw"] = TraceData(
            final_url=trace_data.get("final_url"),
            status=trace_data.get("status"),
            redirect_chain=trace_data.get("redirect_chain", []),
            headers=trace_data.get("headers", {}),
        )

    def get_ssr_raw_trace(self) -> Optional[TraceData]:
        """Return the static fetch trace for this thread, if any."""
        return self._traces().get("ssr_raw")

    def clear_traces(self) -> None:
        """Forget the trace for this thread."""
        self._local.traces = {"ssr_raw": None}

    def get_headers_dict(self, trace_type: str) -> Dict[str, str]:
        """Return the response headers recorded for the given trace type."""
        trace = self._traces().get(trace_type)
        return trace.headers if trace else {}


state_manager = ThreadSafeStateManager()
