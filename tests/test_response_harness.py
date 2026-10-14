"""The response-arms harness must attach the pass history to the view.

tools/diag_response_arms.response_view exists because the harvested states
record passes only on the TableState: without an explicit ActionLog the
CardTracker is empty, view.tracker._pass_history is [] and a
ConstrainedSampler arm silently degrades to the random sampler - a
bit-identical fake control (the "identical output means check the wiring"
rule, applied before the run instead of after).
"""

from __future__ import annotations

import sys

sys.path.insert(0, ".")

from tools.diag_response_arms import _harvest_response, response_view


def test_response_view_carries_pass_history():
    checked = 0
    for seed in range(6):
        st = _harvest_response(96000 + seed)
        if st is None:
            continue
        view = response_view(st)
        tracker = view.tracker
        assert tracker is not None, "view must expose a tracker"
        history = tracker._pass_history
        assert history, (seed, "pass history must not be empty")
        leader = st.table.last_played_player
        # the pass chain after the leader, in seat order, each on the lead
        expected = [(p, st.table.current_combo)
                    for p in range(1, 4) if p not in (leader, 0)]
        assert [(p, c) for p, c in history] == expected, (seed, history)
        checked += 1
    assert checked >= 3, f"only {checked} usable positions"
