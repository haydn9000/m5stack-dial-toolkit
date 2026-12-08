import sys

import pytest

from dial_agent.sources.mac_sensors import aggregate, classify


def test_classify_names_by_chip_generation():
    assert classify("PMU tdie7") == "cpu"
    assert classify("pACC MTR Temp Sensor3") == "cpu"
    assert classify("eACC MTR Temp Sensor0") == "cpu"
    assert classify("GPU MTR Temp Sensor1") == "gpu"
    assert classify("PMU tdev4") is None
    assert classify("PMU tcal") is None
    assert classify("gas gauge battery") is None
    assert classify("NAND CH0 temp") is None


def test_aggregate_takes_hottest_and_ignores_junk():
    rows = [("PMU tdie1", 55.1), ("PMU tdie2", 49.2), ("PMU tdev1", -9201.0),
            ("PMU tcal", 51.8), ("gas gauge battery", 28.0)]
    assert aggregate(rows) == (55, -1)
    rows += [("GPU MTR Temp Sensor0", 41.6), ("GPU MTR Temp Sensor1", 300.0)]
    assert aggregate(rows) == (55, 42)
    assert aggregate([]) == (-1, -1)


@pytest.mark.skipif(sys.platform != "darwin", reason="reads live IOKit sensors")
def test_live_apple_silicon_read_is_plausible():
    from dial_agent.sources.mac_sensors import MacTemps
    cpu, gpu = MacTemps().read()
    assert cpu == -1 or 10 <= cpu <= 120
    assert gpu == -1 or 10 <= gpu <= 120
