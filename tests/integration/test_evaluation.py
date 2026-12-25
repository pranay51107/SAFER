from evaluation.benchmarks.benchmark import run_scenario


def test_clean_beats_jammed_pdr():
    clean = run_scenario("clean", ticks=30, base_packet_loss=0.05, jammed=False, seed=1)
    jammed = run_scenario("jammed", ticks=30, base_packet_loss=0.05, jammed=True, seed=1)
    assert clean["packet_delivery_ratio"] > jammed["packet_delivery_ratio"]
    assert clean["total_bytes"] > 0