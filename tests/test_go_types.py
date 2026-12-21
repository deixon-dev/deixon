"""The shared Go type-spelling predicates (``index/go_types``), one behaviour per test.

Each public predicate is pinned with a positive and a negative case, so a spelling table that drifts
fails here instead of silently misreading a field type in the Alloy skeleton or the structural track.
"""

from __future__ import annotations

from deixon_engine.index.go_types import is_chan, is_int, is_map, is_slice, is_sync, simple


def test_simple_reads_the_last_segment_and_stops_at_a_type_argument():
    assert simple("sync.Mutex") == "Mutex"
    assert simple("*sync.Mutex") == "Mutex"
    assert simple("map[string]int") == "map"
    assert simple("[]byte") == ""
    assert simple("chan T") == "chan T"


def test_is_map_reads_the_map_spelling_or_a_Map_simple_name():
    assert is_map("map[string]int") is True
    assert is_map("Map") is True
    assert is_map("mapx") is False
    assert is_map("[]int") is False
    assert is_map("sync.Mutex") is False


def test_is_slice_reads_a_slice_or_an_array_literal():
    assert is_slice("[]byte") is True
    assert is_slice("[8]byte") is True
    assert is_slice("map[string]int") is False
    assert is_slice("chan T") is False


def test_is_int_reads_only_the_integer_spellings():
    assert is_int("int") is True
    assert is_int("uint64") is True
    assert is_int("byte") is True
    assert is_int("sync.Mutex") is False
    assert is_int("[]int") is False


def test_is_sync_reads_the_sync_primitives():
    assert is_sync("sync.Mutex") is True
    assert is_sync("RWMutex") is True
    assert is_sync("WaitGroup") is True
    assert is_sync("int") is False
    assert is_sync("chan T") is False


def test_is_chan_reads_the_channel_spellings_only():
    assert is_chan("chan T") is True
    assert is_chan("<-chan T") is True
    assert is_chan("chan<- T") is True
    assert is_chan("[]chan T") is False
    assert is_chan("channel") is False
