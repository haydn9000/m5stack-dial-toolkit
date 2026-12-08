import sys

import pytest

from dial_agent.sources.mac_sensors import aggregate, classify


def test_classify_names_by_chip_generation():
    assert classify("PMU tdie7") == "die"
    assert classify("pACC MTR Temp Sensor3") == "cpu"
    assert classify("eACC MTR Temp Sensor0") == "cpu"
    assert classify("GPU MTR Temp Sensor1") == "gpu"
    assert classify("PMU tdev4") is None
    assert classify("PMU tcal") is None
    assert classify("gas gauge battery") is None
    assert classify("NAND CH0 temp") is None


def test_m1_named_sensors_are_averaged_and_junk_ignored():
    rows = [("pACC MTR Temp Sensor0", 60.0), ("eACC MTR Temp Sensor0", 50.0),
            ("GPU MTR Temp Sensor0", 41.0), ("GPU MTR Temp Sensor1", 300.0),
            ("PMU tdev1", -9201.0), ("PMU tcal", 51.8), ("gas gauge battery", 28.0)]
    assert aggregate(rows) == (55.0, 41.0)
    assert aggregate([]) == (-1.0, -1.0)


def test_m2_plus_die_sensors_split_into_cpu_and_gpu_groups():
    # 14 sensors like an M5 Pro: first 8 -> CPU, last 6 -> GPU; duplicates
    # (several services per sensor) and numeric ordering handled.
    rows = [(f"PMU tdie{i}", 60.0) for i in range(1, 9)] + [(f"PMU tdie{i}", 40.0) for i in range(9, 15)]
    rows += [("PMU tdie10", 40.0), ("PMU tdie1", 60.0)]
    assert aggregate(rows) == (60.0, 40.0)
    # a chip with 9 die sensors: 5 CPU / 4 GPU
    rows = [(f"PMU tdie{i}", 70.0) for i in range(1, 6)] + [(f"PMU tdie{i}", 30.0) for i in range(6, 10)]
    assert aggregate(rows) == (70.0, 30.0)


def test_single_die_sensor_is_cpu_only():
    assert aggregate([("PMU tdie1", 50.0)]) == (50.0, -1.0)


@pytest.mark.skipif(sys.platform != "darwin", reason="reads live IOKit sensors")
def test_live_apple_silicon_read_is_plausible():
    from dial_agent.sources.mac_sensors import MacTemps
    cpu, gpu = MacTemps().read()
    assert cpu == -1 or 10 <= cpu <= 120
    assert gpu == -1 or 10 <= gpu <= 120
