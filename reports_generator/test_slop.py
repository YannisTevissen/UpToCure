"""The slop check and the guarded edit pass run on every newly generated report."""

from types import SimpleNamespace

import slop

REPORT = """---
title: X
---

# X

## Overview

**Gene therapy.** AAV9 reached 3 of 4 infants—a pivotal result, highlighting the promise of [GC301](https://a.org/1).

Plain sentence with 52 weeks of data [GC301](https://a.org/1).

## References

- [GC301](https://a.org/1) — Ma et al., 2025.
"""

CLEAN = REPORT.replace("**Gene therapy.** ", "").replace(
    "infants—a pivotal result, highlighting the promise of", "infants in"
)


def _client(reply: str):
    return SimpleNamespace(chat=lambda *a, **k: reply)


def test_flags_named_patterns_but_not_reference_list():
    names = {h.pattern for h in slop.find_slop(REPORT)}
    assert names == {"em dash", "bold run-in label", "stock word", "comment -ing clause"}
    assert slop.find_slop(CLEAN) == []  # the `— Author` reference separator is fine


def test_edit_kept_when_facts_survive():
    assert slop.unslop(REPORT, _client(CLEAN)) == CLEAN.strip()


def test_edit_dropped_when_a_number_or_link_changes():
    assert slop.unslop(REPORT, _client(CLEAN.replace("3 of 4", "4 of 4"))) == REPORT
    assert slop.unslop(REPORT, _client(CLEAN.replace("https://a.org/1", "https://b.org"))) == REPORT


def test_failed_call_keeps_original():
    def boom(*a, **k):
        raise RuntimeError("down")
    assert slop.unslop(REPORT, SimpleNamespace(chat=boom)) == REPORT
