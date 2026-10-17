"""Phase 6 derived layer: read-only, rebuildable projections over authoritative evidence.

Nothing in this package writes. It reads the authoritative stores (Seeds, WorkEntry
Agreements and receipts, escrow, registry), derives views from them, and keeps the result
only in memory. Discarding the cache can never change authoritative state.
"""
