"""STAND-IN for the rules track (built by a teammate, not present in this repository).

Part 2's design doc assumes a rules track at backend/app/guideline/ (rules.py, safe_expr.py, an evaluation entry
point) with rule tables in rules/. None of it was available when Part 2 was built (ADR P2-001). This package is a
minimal stand-in written ONLY from the contract in designdoc2.md section 5.1, so Part 2 can be built and tested
end to end. Part 2 reaches it only through config/rules_track.yaml; pointing that file at the real rules track
replaces this package without any Part 2 code change. Part 2 code never writes here (test X4).
"""
