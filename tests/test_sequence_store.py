"""Tests für den SequenceStore."""

from sequence_store import SequenceStore


def test_sequence_starts_at_zero_by_default():
    store = SequenceStore()

    assert store.next() == 0
    assert store.next() == 1


def test_sequence_starts_at_seed():
    store = SequenceStore(seed=5)

    assert store.next() == 5
    assert store.next() == 6


def test_sequence_instances_are_independent():
    """Zwei Instanzen teilen keinen Zustand — der Grund, warum der Zähler
    pro Prozess genau einmal erzeugt werden muss."""
    first = SequenceStore(seed=10)
    second = SequenceStore(seed=10)

    assert first.next() == 10
    assert second.next() == 10
