import unittest
from scripts.benchmark_network import stage_sample

class StageTimingTests(unittest.TestCase):
    def test_additive_local_durations_not_independent_percentile_sums(self):
        row=stage_sample("sample-fixture",0.0,0.060,0.091,
                         {"start":0.010,"first":0.030,"done":0.065},
                         {"ingress":0.005,"first_send":0.040,"done_send":0.070})
        self.assertEqual(row["first_overhead_ms"],40)
        self.assertEqual(row["done_overhead_ms"],36)
        self.assertAlmostEqual(row["first_overhead_ms"],
            sum(row[k] for k in ("client_to_gateway_ms","gateway_to_provider_ms",
                                 "provider_first_to_gateway_ms","gateway_first_to_client_ms")),places=3)
        self.assertAlmostEqual(row["done_overhead_ms"],
            sum(row[k] for k in ("client_to_gateway_ms","gateway_to_provider_ms",
                                 "provider_done_to_gateway_ms","gateway_done_to_client_ms")),places=3)
        self.assertEqual(row["gateway_first_boundary_ms"],15)
        self.assertEqual(row["gateway_done_boundary_ms"],10)

    def test_impossible_or_nonfinite_clock_order_is_rejected(self):
        provider={"start":0.010,"first":0.030,"done":0.065}
        for gateway in [
            {"ingress":0.015,"first_send":0.04,"done_send":0.07},
            {"ingress":0.005,"first_send":0.025,"done_send":0.07},
            {"ingress":0.005,"first_send":0.04,"done_send":float("nan")},
        ]:
            with self.assertRaises(RuntimeError):
                stage_sample("sample-fixture",0,0.060,0.091,provider,gateway)
