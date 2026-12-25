from dandy_ide.infrastructure.system_stats import ProcStatsRepository


class FakeClock:
    def __init__(self):
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def write_proc(root, cpu="cpu  100 0 50 800 50 0 0 0 0 0", rx=1024, tx=2048):
    (root / "net").mkdir(parents=True, exist_ok=True)
    (root / "meminfo").write_text("MemTotal:       1000 kB\nMemAvailable:    400 kB\n")
    (root / "stat").write_text(cpu + "\n")
    (root / "net" / "dev").write_text(
        "Inter-|   Receive                                                |  Transmit\n"
        " face |bytes    packets errs drop fifo frame compressed multicast|"
        "bytes    packets errs drop fifo colls carrier compressed\n"
        f"  eth0: {rx} 0 0 0 0 0 0 0 {tx} 0 0 0 0 0 0 0\n"
    )


def test_first_read_reports_memory_and_zero_deltas(tmp_path):
    write_proc(tmp_path)
    stats = ProcStatsRepository(tmp_path, FakeClock()).read()
    assert stats.memory == 60.0
    assert stats.processor_percent == 0.0
    assert stats.network == 0.0
    assert stats.network_down == 0.0
    assert stats.network_up == 0.0
    assert 0.0 <= stats.pressure <= 1.0


def test_second_read_computes_cpu_and_network_deltas(tmp_path):
    clock = FakeClock()
    repository = ProcStatsRepository(tmp_path, clock)
    write_proc(tmp_path)
    repository.read()
    clock.now = 1.0
    write_proc(tmp_path, cpu="cpu  100 0 100 850 50 0 0 0 0 0", rx=2048, tx=4096)
    stats = repository.read()
    assert stats.processor_percent == 50.0
    assert stats.network_down == 1.0
    assert stats.network_up == 2.0
    assert stats.network == 3.0


def test_missing_available_memory_counts_all_used(tmp_path):
    write_proc(tmp_path)
    (tmp_path / "meminfo").write_text("MemTotal:       1000 kB\n")
    stats = ProcStatsRepository(tmp_path, FakeClock()).read()
    assert stats.memory == 100.0


def test_memory_gigabytes_and_load_average_are_parsed(tmp_path):
    write_proc(tmp_path)
    (tmp_path / "meminfo").write_text(
        f"MemTotal:       {16 * 1024 * 1024} kB\n"
        f"MemAvailable:   {6 * 1024 * 1024} kB\n"
    )
    (tmp_path / "loadavg").write_text("1.75 1.40 1.20 2/412 12345\n")
    stats = ProcStatsRepository(tmp_path, FakeClock()).read()
    assert round(stats.memory_total_gb, 2) == 16.0
    assert round(stats.memory_used_gb, 2) == 10.0
    assert stats.load_average == 1.75
