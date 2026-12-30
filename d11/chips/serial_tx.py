"""Shared byte-level TX clock for the offline DUART and ACIA models.

A queued None represents a timed character with no external delivery (e.g.
local loopback). This models queue timing, not physical UART FIFO depth.
"""


def enqueue(queue, remaining, value, char_time):
    if char_time <= 0:
        raise ValueError('character time must be positive')
    queue.append(value)
    return remaining if remaining > 0 else char_time


def advance(queue, remaining, seconds, char_time):
    """Return (remaining time, completed external bytes) in wire order."""
    if seconds < 0 or char_time <= 0:
        raise ValueError('invalid serial clock')
    completed = []
    while queue and seconds >= remaining:
        seconds -= remaining
        value = queue.pop(0)
        if value is not None:
            completed.append(value)
        remaining = char_time if queue else 0.0
    return (max(0.0, remaining - seconds) if queue else 0.0), completed
