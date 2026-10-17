"""Derived (read-only) projections over authoritative state (Phase 6).

Everything under ``app.derived`` reads authoritative stores through one EvidenceSnapshot and
returns computed views. Nothing here writes: no Seed, audit event, Agreement transition or file.
A derived view can always be discarded and rebuilt from the stores plus ``config/*.json``.
"""
