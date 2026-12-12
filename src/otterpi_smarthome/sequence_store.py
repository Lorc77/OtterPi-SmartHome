"""Fortlaufende Sequence pro SmartHome-Logger.

Der Zähler lebt im Speicher. Der Startwert kommt aus der Datenbank
(``BatchStore.max_sequence()``), damit ein Neustart oder ein Restore keine
Nummer doppelt vergibt.

Bis v1.0.0 gab es dafür eine Datei. Sie kostete einen Schreibzugriff pro
Paket auf die SD-Karte und war nach einem Restore die einzige Quelle für den
Zähler — ging sie verloren, kollidierte jedes Paket mit
``UNIQUE(logger_id, sequence)`` und wurde stillschweigend verworfen.
"""

import threading


class SequenceStore:
    def __init__(self, seed: int = 0) -> None:
        """``seed`` ist die nächste freie Sequence laut Datenbank."""
        self._current = seed - 1
        self._lock = threading.Lock()

    def next(self) -> int:
        with self._lock:
            self._current += 1
            return self._current
