import json, os, random, shutil, tempfile, unittest
import numpy as np
import helpers
from casecount import case, close
from fixtures_engine import FIXTURES
from jyotish import ml, traits as T, features as F, synth, learning, core


class MLToolkit(unittest.TestCase):
    def test_ridge_matches_lstsq_for_tiny_lambda(self):
        rng = np.random.default_rng(0)
        for _ in range(200):
            n, d = int(rng.integers(8, 30)), int(rng.integers(2, 7))
            X = rng.normal(size=(n, d)); w = rng.normal(size=d); y = X @ w
            got = ml.ridge_fit(X, y, 1e-9)
            case(self, np.allclose(got, w, atol=1e-5), "recovers exact linear model")

    def test_ridge_primal_dual_equivalence(self):
        rng = np.random.default_rng(1)
        for _ in range(200):
            n, d = int(rng.integers(2, 8)), int(rng.integers(8, 30))   # n < d -> dual path
            X = rng.normal(size=(n, d)); y = rng.normal(size=n); lam = float(rng.uniform(0.1, 10))
            dual = ml.ridge_fit(X, y, lam)
            primal = np.linalg.solve(X.T @ X + lam * np.eye(d), X.T @ y)
            case(self, np.allclose(dual, primal, atol=1e-8))

    def test_ridge_shrinks_with_lambda(self):
        rng = np.random.default_rng(2)
        X = rng.normal(size=(40, 5)); y = rng.normal(size=40)
        norms = [np.linalg.norm(ml.ridge_fit(X, y, l)) for l in (0.01, 1, 10, 100, 1000)]
        self.assertTrue(all(a >= b for a, b in zip(norms, norms[1:])))
        with self.assertRaises(ValueError):
            ml.ridge_fit(X, y, 0.0)

    def test_loo_guard_detects_signal_vs_noise(self):
        rng = np.random.default_rng(3)
        wins_signal = wins_noise = 0
        for _ in range(60):
            X = rng.normal(size=(30, 6))
            ysig = X @ np.array([1, -1, 0.5, 0, 0, 0]) + 0.1 * rng.normal(size=30)
            ynoise = rng.normal(size=30) * 0.5
            e0, e1 = ml.loo_mse_ridge(X, ysig, 8.0); wins_signal += e1 < 0.9 * e0
            e0, e1 = ml.loo_mse_ridge(X, ynoise, 8.0); wins_noise += e1 < 0.9 * e0
            self.assertEqual(ml.loo_mse_ridge(X[:2], ysig[:2], 8.0)[1], float("inf"))
        self.assertGreaterEqual(wins_signal, 58)
        self.assertLessEqual(wins_noise, 6)       # false-positive rate of a 0.9x LOO rule (<= 10%)

    def test_beta_posterior(self):
        b = ml.Beta()
        close(self, b.mean, 0.5, 1e-12)
        for _ in range(30): b.update(True)
        for _ in range(10): b.update(False)
        close(self, b.mean, 33 / 46, 1e-12)
        lo, hi = b.interval()
        self.assertTrue(0 <= lo < b.mean < hi <= 1)
        self.assertEqual(ml.Beta.from_dict(b.to_dict()).mean, b.mean)
        # more data -> tighter interval
        w1 = ml.Beta(hits=3, misses=1).interval(); w2 = ml.Beta(hits=300, misses=100).interval()
        self.assertGreater(w1[1] - w1[0], w2[1] - w2[0])

    def test_knn_exact(self):
        rng = np.random.default_rng(4)
        for _ in range(100):
            X = rng.normal(size=(30, 5)); q = X[7:8] + 1e-6
            self.assertEqual(ml.knn(q, X, 1)[0][0], 7)
        self.assertEqual(ml.knn(np.zeros((1, 3)), np.zeros((0, 3)), 3), [])

    def test_permutation_test_power_and_calibration(self):
        windows = [(100, 130), (400, 430), (800, 830)]              # covers 90 of 1000 days
        events_in = [110, 410, 815]
        r = ml.permutation_pvalue(events_in, windows, (0, 1000), 2000, seed=1)
        self.assertLess(r["p_value"], 0.01)
        self.assertEqual(r["observed"], 1.0)
        close(self, r["coverage"], 0.09, 1e-9)
        # under the null, p-values must not be systematically small
        rng = random.Random(5)
        small = 0
        trials = 120
        for t in range(trials):
            ev = [rng.uniform(0, 1000) for _ in range(3)]
            p = ml.permutation_pvalue(ev, windows, (0, 1000), 400, seed=t)["p_value"]
            small += p < 0.05
        self.assertLess(small / trials, 0.12)

    def test_brier_and_sigmoid(self):
        close(self, ml.brier([1, 0], [1, 0]), 0.0, 1e-12)
        close(self, ml.brier([0.5], [1]), 0.25, 1e-12)
        self.assertTrue(np.all((ml.sigmoid(np.linspace(-1000, 1000, 11)) >= 0)))


class TraitPrior(unittest.TestCase):
    def test_every_rule_feature_exists_and_weights_signed(self):
        names = set(F.names())
        for tn, spec in T.TRAITS.items():
            for f, w, why in spec["rules"]:
                case(self, f in names and isinstance(w, float) and why)

    def test_scores_bounded_and_population_centered(self):
        rng = random.Random(77)
        scores = {t: [] for t in T.TRAIT_NAMES}
        m = T.TraitModel()
        for _ in range(250):
            ch = synth.random_chart(rng)
            out = m.predict(ch)
            for t, v in out.items():
                case(self, 0.0 <= v["score"] <= 1.0 and v["score"] == v["prior"])
                scores[t].append(v["score"])
        for t, v in scores.items():
            case(self, 0.35 < float(np.mean(v)) < 0.65, f"{t} mean {np.mean(v)}")
            case(self, float(np.std(v)) > 0.1, f"{t} has spread {np.std(v)}")

    def test_explanations_reference_real_rules(self):
        ch = helpers.lite(FIXTURES[-1])
        out = T.TraitModel().predict(ch)
        for t, v in out.items():
            rules = {r[0] for r in T.TRAITS[t]["rules"]}
            case(self, all(r["feature"] in rules for r in v["reasons"]))
            case(self, len(v["reasons"]) <= 4)

    def test_band_boundaries(self):
        self.assertEqual(T.band(0.9), "very strong"); self.assertEqual(T.band(0.7), "strong")
        self.assertEqual(T.band(0.5), "moderate"); self.assertEqual(T.band(0.3), "mild")
        self.assertEqual(T.band(0.05), "low")


class TraitLearning(unittest.TestCase):
    """Does the learner actually learn? Synthetic ground truth with a hidden rule the prior does not know."""

    def _world(self, n, seed, noise=0.03):
        rng = random.Random(seed)
        pop = T.population()
        hidden = np.zeros(len(T.FEATURE_ORDER))
        hidden[T.FEATURE_ORDER.index("str_Moon")] = 0.8
        hidden[T.FEATURE_ORDER.index("house_10")] = -0.6
        out = []
        for _ in range(n):
            ch = synth.random_chart(rng)
            x = np.array(F.to_vector(F.extract(ch), T.FEATURE_ORDER))
            truth = float(np.clip(T.prior_scores(x)[0] + (x - pop["mu_x"]) @ hidden
                                  + rng.gauss(0, noise), 0, 1))
            out.append((ch, {"leadership": truth}))
        return out

    def test_learning_improves_heldout_error_with_enough_data(self):
        train = self._world(200, 1); test = self._world(150, 2)
        m = T.TraitModel(); rep = m.fit(train)
        self.assertTrue(rep["leadership"]["delta_enabled"])
        e_prior = np.mean([(T.TraitModel().predict(c)["leadership"]["score"] - r["leadership"]) ** 2 for c, r in test])
        e_learn = np.mean([(m.predict(c)["leadership"]["score"] - r["leadership"]) ** 2 for c, r in test])
        self.assertLess(e_learn, 0.8 * e_prior)

    def test_guard_refuses_to_learn_noise_around_a_correct_prior(self):
        """Labels = prior + pure noise: there is nothing to learn, so nothing may be switched on."""
        enabled = 0
        for seed in range(12):
            rng = random.Random(100 + seed)
            samples = []
            for _ in range(40):
                ch = synth.random_chart(rng)
                p = T.TraitModel().predict(ch)["leadership"]["prior"]
                samples.append((ch, {"leadership": float(np.clip(p + rng.gauss(0, 0.05), 0, 1))}))
            enabled += bool(T.TraitModel().fit(samples)["leadership"]["delta_enabled"])
        self.assertLessEqual(enabled, 1)

    def test_useless_prior_is_unlearned(self):
        """If labels ignore the chart entirely, the learner is allowed to flatten the prior (and does)."""
        rng = random.Random(3)
        samples = [(synth.random_chart(rng), {"leadership": rng.random()}) for _ in range(80)]
        test = [(synth.random_chart(rng), rng.random()) for _ in range(80)]
        m = T.TraitModel(); m.fit(samples)
        e_prior = np.mean([(T.TraitModel().predict(c)["leadership"]["score"] - y) ** 2 for c, y in test])
        e_learn = np.mean([(m.predict(c)["leadership"]["score"] - y) ** 2 for c, y in test])
        self.assertLessEqual(e_learn, e_prior * 1.05)

    def test_one_chart_cannot_move_the_population_model(self):
        ch = helpers.lite(FIXTURES[-1])
        m = T.TraitModel(); rep = m.fit([(ch, {"leadership": 0.95})])
        self.assertEqual(float(m.offset[T.TRAIT_NAMES.index("leadership")]), 0.0)
        other = helpers.lite(FIXTURES[0])
        self.assertEqual(m.predict(other)["leadership"]["score"], T.TraitModel().predict(other)["leadership"]["score"])
        self.assertIn("collecting data", rep["leadership"]["status"])

    def test_offset_applies_once_enough_charts_and_is_capped(self):
        rng = random.Random(6)
        samples = [(synth.random_chart(rng), {"dominance": 1.0}) for _ in range(20)]
        m = T.TraitModel(); m.fit(samples)
        off = float(m.offset[T.TRAIT_NAMES.index("dominance")])
        self.assertLessEqual(abs(off), T.TraitModel.MAX_ABS_OFFSET + 1e-12)

    def test_persistence_roundtrip_and_schema_guard(self):
        d = tempfile.mkdtemp()
        try:
            rng = random.Random(8)
            m = T.TraitModel(); m.fit([(synth.random_chart(rng), {"ambition": rng.random()}) for _ in range(12)])
            path = os.path.join(d, "m.json"); m.save(path)
            m2 = T.TraitModel.load(path)
            self.assertTrue(np.allclose(m.offset, m2.offset)); self.assertTrue(np.allclose(m.delta, m2.delta))
            with open(path) as fh:
                data = json.load(fh)
            data["features"] = data["features"][:-1]
            with open(path, "w") as fh:
                json.dump(data, fh)
            self.assertEqual(float(np.abs(T.TraitModel.load(path).offset).sum()), 0.0)
            self.assertEqual(float(np.abs(T.TraitModel.load(os.path.join(d, "nope.json")).offset).sum()), 0.0)
        finally:
            shutil.rmtree(d)


class LearningStore(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        os.environ["SD_ML_DIR"] = self.d
        learning._cache.clear()
        self.chart = helpers.lite(FIXTURES[-1])

    def tearDown(self):
        os.environ.pop("SD_ML_DIR", None)
        learning._cache.clear()
        shutil.rmtree(self.d)

    def test_label_validation(self):
        with self.assertRaises(ValueError):
            learning.add_label(self.chart, {"nonsense": 0.5})
        with self.assertRaises(ValueError):
            learning.add_label(self.chart, {"leadership": 1.5})

    def test_dedupe_by_chart_id_keeps_latest(self):
        learning.add_label(self.chart, {"leadership": 0.2}, chart_id="a" * 16)
        learning.add_label(self.chart, {"leadership": 0.9}, chart_id="a" * 16)
        learning.add_label(self.chart, {"leadership": 0.5}, chart_id="b" * 16)
        labs = learning.load_labels()
        self.assertEqual(len(labs), 2)
        self.assertEqual(sorted(l["ratings"]["leadership"] for l in labs), [0.5, 0.9])

    def test_personalize_blends_own_rating(self):
        learning.add_label(self.chart, {"leadership": 1.0, "dominance": 0.0}, chart_id="c" * 16)
        out = learning.personalize(self.chart)
        base = T.TraitModel().predict(self.chart)
        for t, r in (("leadership", 1.0), ("dominance", 0.0)):
            exp = 0.4 * base[t]["score"] + 0.6 * r
            close(self, out[t]["score"], exp, 1e-9)
            self.assertIn("own rating", out[t]["source"])
        self.assertEqual(out["ambition"]["source"], "classical rules")
        self.assertEqual(out["ambition"]["score"], base["ambition"]["score"])
        other = helpers.lite(FIXTURES[0])
        self.assertNotIn("self_report", learning.personalize(other)["leadership"])

    def test_reliability_book(self):
        for _ in range(8): learning.record_outcome("sun_strong_leadership", True)
        for _ in range(2): learning.record_outcome("sun_strong_leadership", False)
        r = learning.reliability("sun_strong_leadership")
        self.assertEqual(r["n"], 10)
        close(self, r["mean"], 11 / 16, 1e-9)
        self.assertEqual(learning.reliability("unknown_rule")["n"], 0)

    def test_retrain_throttle(self):
        learning.retrain_throttled()
        again = learning.retrain_throttled()
        self.assertTrue(again.get("throttled"))

    def test_similar_charts(self):
        rng = random.Random(10)
        for i in range(6):
            learning.add_label(synth.random_chart(rng), {"leadership": 0.5}, chart_id=f"{i:016x}")
        res = learning.similar_charts(self.chart, 3)
        self.assertEqual(len(res), 3)
        self.assertTrue(all(res[i]["distance"] <= res[i + 1]["distance"] for i in range(2)))

    def test_seed_file_loads_when_present(self):
        seed = {"profiles": [{"name": "t", "chart": {"asc": self.chart["asc"], "planets": self.chart["planets"]},
                              "ratings": {"leadership": 0.9}}]}
        with open(os.path.join(self.d, "seed_profiles.local.json"), "w") as fh:
            json.dump(seed, fh)
        self.assertEqual(len(learning.load_seeds()), 1)
        rep = learning.retrain(save=False)
        self.assertEqual(rep["n_samples"], 1)


if __name__ == "__main__":
    unittest.main()
