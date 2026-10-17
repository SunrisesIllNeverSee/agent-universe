"""Derived (read-only) projections over authoritative state (Phase 6).

Everything under ``app.derived`` reads authoritative stores and returns computed views. Nothing
here writes: no Seed, audit event, Agreement transition or file. A derived view can always be
discarded and rebuilt from the stores plus ``config/*.json``.

Two derived families live here, each with its own snapshot and allowlist module (they were built
on separate branches with different snapshot shapes and are kept separate on purpose):

* 6A entity / world: ``evidence``, ``projection``, ``nodes``, ``world`` (routes: app/routes/derived.py)
* 6B refinery:       ``refinery_evidence``, ``refinery_projection``, ``refinery`` (routes: app/routes/refinery.py)
"""
