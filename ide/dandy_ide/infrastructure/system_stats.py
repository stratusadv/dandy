import time
from collections.abc import Callable
from pathlib import Path

from dandy_ide.domain.workspace import SystemStats


class ProcStatsRepository:
    def __init__(
        self, proc_root: Path = Path('/proc'), clock: Callable[[], float] = time.monotonic
    ) -> None:
        self.proc_root = Path(proc_root)
        self.clock = clock
        self._last_cpu: tuple[int, int] | None = None
        self._last_net: tuple[int, int] | None = None
        self._last_time: float | None = None

    def read(self) -> SystemStats:
        now = self.clock()
        memory_percent, memory_used_gb, memory_total_gb = self._memory_stats()
        network_down, network_up = self._network_kbps(now)
        return SystemStats(
            memory=memory_percent,
            processor_percent=self._cpu_percent(),
            network=network_down + network_up,
            network_down=network_down,
            network_up=network_up,
            memory_used_gb=memory_used_gb,
            memory_total_gb=memory_total_gb,
            load_average=self._load_average(),
        )

    def _memory_stats(self) -> tuple[float, float, float]:
        total = 0
        available = 0
        found_total = False
        found_available = False
        try:
            with (self.proc_root / 'meminfo').open(encoding='utf-8') as handle:
                for line in handle:
                    key, _, rest = line.partition(':')
                    if key == 'MemTotal':
                        parts = rest.split()
                        if parts and parts[0].isdigit():
                            total = int(parts[0])
                            found_total = True
                    elif key == 'MemAvailable':
                        parts = rest.split()
                        if parts and parts[0].isdigit():
                            available = int(parts[0])
                            found_available = True
                    if found_total and found_available:
                        break
        except OSError:
            return (0.0, 0.0, 0.0)
        if total <= 0:
            return (0.0, 0.0, 0.0)
        used = max(0, total - available)
        gib_divisor = 1024.0 * 1024.0
        return (100.0 * used / total, used / gib_divisor, total / gib_divisor)

    def _load_average(self) -> float:
        try:
            with (self.proc_root / 'loadavg').open(encoding='utf-8') as handle:
                first_token = handle.readline().split()
        except OSError:
            return 0.0
        if not first_token:
            return 0.0
        try:
            return max(0.0, float(first_token[0]))
        except ValueError:
            return 0.0

    def _cpu_percent(self) -> float:
        try:
            with (self.proc_root / 'stat').open(encoding='utf-8') as handle:
                first_line = handle.readline()
        except OSError:
            return 0.0
        if not first_line:
            return 0.0
        times = [int(value) for value in first_line.split()[1:]]
        if len(times) < 4:
            return 0.0
        idle = times[3] + (times[4] if len(times) > 4 else 0)
        total = sum(times)
        previous = self._last_cpu
        self._last_cpu = (idle, total)
        if previous is None or total - previous[1] <= 0:
            return 0.0
        return 100.0 * (1.0 - (idle - previous[0]) / (total - previous[1]))

    def _network_kbps(self, now: float) -> tuple[float, float]:
        try:
            with (self.proc_root / 'net' / 'dev').open(encoding='utf-8') as handle:
                lines = handle.readlines()[2:]
        except OSError:
            return (0.0, 0.0)
        rx_total = 0
        tx_total = 0
        for line in lines:
            _, _, rest = line.partition(':')
            fields = rest.split()
            if len(fields) >= 9:
                rx_total += int(fields[0])
                tx_total += int(fields[8])
        previous_net, previous_time = self._last_net, self._last_time
        self._last_net, self._last_time = (rx_total, tx_total), now
        if previous_net is None or previous_time is None or now <= previous_time:
            return (0.0, 0.0)
        elapsed = now - previous_time
        down_kbps = max(0.0, (rx_total - previous_net[0]) / 1024.0 / elapsed)
        up_kbps = max(0.0, (tx_total - previous_net[1]) / 1024.0 / elapsed)
        return (down_kbps, up_kbps)
