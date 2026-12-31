"""All boards of the control with a common time base.

One slice is 250 µs of machine time; the boards run one after the other.
"""
import ctypes
import re
from datetime import datetime

from .boards import GLOBAL_000, GLOBAL_020, NGE, NPP, NRP, NSI
from .nbp import NBP
from .npc import NPC

GLOBAL_SIZE = 0x20000
CMOS_SIZE = 0x10000
CYCLES = 2000                                    # per slice, 8 MHz boards
SLICE_SECONDS = CYCLES / 8e6
SECOND = round(1 / SLICE_SECONDS)                # slices per second of machine time
NGE_TICK = 40                                    # slices between two NGE timer interrupts


class System:
    def __init__(self, firmware, cmos=None, clock=datetime(2000, 1, 1), parts=1):
        """cmos: 64 KiB content of the battery-backed RAM, None = empty.
        parts: splits a slice for finer timing between the boards (1, 2, 5, 10, 25)."""
        if CYCLES % (8 * parts):
            raise ValueError('parts must divide the slice into whole cycles')
        self.firmware = firmware
        self.version = firmware.version
        self.parts = parts
        self.global_ram = (ctypes.c_uint8 * GLOBAL_SIZE)()
        self.cmos = (ctypes.c_uint8 * CMOS_SIZE)()
        if cmos is not None:
            self.cmos[:] = cmos
        g, c = self.global_ram, self.cmos
        self.npp = NPP(firmware.npp(), g, c, clock)
        self.nge = NGE(firmware.nge(), g, c)
        self.nsi = NSI(firmware.nsi(), g, c)
        self.nrp = NRP(firmware.nrp(), g, c)
        self.npc = NPC(firmware.npc(), firmware.npm(), g, self.version)
        self.nbp = NBP(firmware.nbp())
        self.boards = [self.npp, self.nge, self.nsi, self.nrp]
        for b in self.boards + [self.nbp]:
            b.reset()
        # Panel bus: every character reaches both ends, also the sender; the
        # panel switches its receiver off while it sends (latch 0x6006 bit 6).
        channel, acia = self.nsi.duart2.a, self.nbp.acia

        def bus(b):
            channel.receive(b)
            if not self.nbp.io.get(0x6006, 0) & 0x40:
                acia.receive(b)
        channel.sink = acia.sink = bus
        self.slice = 0

    def close(self):
        for b in self.boards + [self.npc, self.nbp]:
            b.close()

    def run(self, slices):
        """(None, 'slice'), or (board, reason) if a board stopped:
        'breakpoint', 'watch' or 'error' (see board.error)."""
        quantum = CYCLES // self.parts
        seconds = quantum / 8e6
        for _ in range(slices):
            self.slice += 1
            if self.slice % NGE_TICK == 0:
                self.nge.set_irq(2)              # until the NGE takes it back
            for _ in range(self.parts):
                self.nrp.poll_mailbox()
                self.nsi.poll_mailbox()
                self.nsi.tick(seconds)
                self.npp.tick(seconds)
                self.nrp.tick(seconds)
                if self.npc.run(quantum // 2) != 'slice':
                    return self.npc, 'error'
                self.nbp.acia.tick(seconds)
                if self.nbp.run(quantum // 8) != 'slice':
                    return self.nbp, 'error'
                for b in self.boards:
                    reason = b.run(quantum)
                    if reason != 'slice':
                        return b, reason
        return None, 'slice'

    def power_down(self, max_slices=4000):
        """Switches off: power-fail interrupt, then the firmware seals the CMOS
        and stops. True if sealed; do not run the System any further."""
        end = re.search(rb'\x4e\x75\x4e\x73\x4e\xb9....\x4e\x72\x27\x00\x60\xfa', bytes(self.npp.rom), re.S)
        end = end.start() + 10 if end else None  # STOP #$2700 / BRA back after the call
        self.npp.power_fail = True
        self.npp.update_irq()
        for _ in range(max_slices):
            self.run(1)
            if end is not None and end <= self.npp.pc <= end + 4 and self.cmos[0x5020] == 0:
                return True
        return False

    def global_bytes(self, address, n):
        """Global RAM by board address (0xFE0000... or 0xFFFE0000...)."""
        o = address - (GLOBAL_020 if address >= GLOBAL_020 else GLOBAL_000)
        return bytes(self.global_ram[o:o + n])
