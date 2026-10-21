"""
Integration of the precision core into the existing engine files.

astropy / geopy / timezonefinder are not needed to test the PURE parts of
astro.py and angles.py, so they are replaced by inert stubs here. Tests
that need the real ephemeris live in test_astropy_oracle.py and
activate only where astropy is installed (e.g. inside the Docker image).
"""
import ast, os, py_compile, sys, types, unittest, random
import helpers
from casecount import case, close, angle_close
from jyotish import precision as P

ROOT = helpers.ROOT
ARC = 1 / 3600.0


class _Any:
    def __getattr__(self, k): return _Any()
    def __call__(self, *a, **k): return _Any()


def _load_astro():
    for n in ["astropy", "astropy.units", "astropy.time", "astropy.coordinates", "geopy",
              "geopy.geocoders", "timezonefinder"]:
        sys.modules.setdefault(n, types.ModuleType(n))
    sys.modules["astropy.time"].Time = _Any
    for k in ["get_body", "solar_system_ephemeris", "GeocentricTrueEcliptic", "EarthLocation", "SkyCoord",
              "AltAz", "get_sun", "get_moon", "ICRS", "GCRS", "CartesianRepresentation", "Angle",
              "Longitude", "Latitude"]:
        setattr(sys.modules["astropy.coordinates"], k, _Any())
    sys.modules["geopy.geocoders"].Nominatim = _Any
    sys.modules["timezonefinder"].TimezoneFinder = _Any
    import importlib
    return importlib.import_module("astro")


class EnginePatches(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.astro = _load_astro()
        import angles
        cls.angles = angles

    def test_ayanamsa_is_now_true_lahiri(self):
        rng = random.Random(1)
        for _ in range(500):
            jd = rng.uniform(2415020, 2488070)
            close(self, self.astro.calculate_lahiri_ayanamsa(jd), P.lahiri_true(jd) % 360, 1e-12)

    def test_linear_fallback_close_to_mean_ayanamsa(self):
        for jd in [2415020, 2430000, 2440000, 2450049.9, 2451545, 2460000, 2470000, 2488000]:
            d = abs(self.astro._calculate_lahiri_ayanamsa_linear(jd) - P.lahiri_mean(jd)) / ARC
            case(self, d < 6.0, f"linear vs SE-mean at {jd}: {d:.2f}\"")

    def test_fallback_when_precision_import_fails(self):
        from unittest import mock
        boom = RuntimeError("precision core unavailable")
        with mock.patch.object(P, "lahiri_true", side_effect=boom), \
                mock.patch.object(P, "nutation", side_effect=boom):
            jd = 2450049.9
            self.assertEqual(self.astro.calculate_lahiri_ayanamsa(jd),
                             self.astro._calculate_lahiri_ayanamsa_linear(jd) % 360)
            T = (jd - 2451545.0) / 36525.0
            plain = (125.04452 - 1934.136261 * T + 0.0020708 * T * T + T ** 3 / 450000.0) % 360
            close(self, self.astro.calculate_rahu(jd), plain, 1e-12)

    def test_rahu_nutation_cancels_in_sidereal(self):
        rng = random.Random(2)
        for _ in range(500):
            jd = rng.uniform(2415020, 2488070)
            T = (jd - 2451545.0) / 36525.0
            mean = (125.04452 - 1934.136261 * T + 0.0020708 * T * T + T ** 3 / 450000.0) % 360
            sid = (self.astro.calculate_rahu(jd) - self.astro.calculate_lahiri_ayanamsa(jd)) % 360
            angle_close(self, sid, mean - P.lahiri_mean(jd), 1e-9, "sidereal Rahu = mean node - mean ayanamsa")

    def test_angles_use_apparent_time_and_true_obliquity(self):
        rng = random.Random(3)
        for _ in range(300):
            jd = rng.uniform(2415020, 2488070)
            jdt = P.jd_tt_from_ut(jd)
            gast, eps, precise = self.angles.apparent_sidereal_and_obliquity(jd, jdt)
            self.assertTrue(precise)
            angle_close(self, gast, P.gast(jd, jdt), 1e-12)
            close(self, eps, P.true_obliquity(jdt), 1e-12)

    def test_chart_angles_dict_consistent_with_precision(self):
        rng = random.Random(4)
        for _ in range(100):
            jd = rng.uniform(2430000, 2470000); jdt = P.jd_tt_from_ut(jd)
            lat, lon = rng.uniform(-60, 60), rng.uniform(-180, 180)
            ref = P.chart_angles_precise(jd, lat, lon, jdt)
            out = self.angles.chart_angles(jd, jdt, lat, lon, ref["ayanamsa_true_deg"], ref["asc_sidereal_deg"])
            angle_close(self, out["local_sidereal_time_deg"], ref["last_deg"], 1e-9)
            angle_close(self, out["midheaven_sidereal"], ref["mc_sidereal_deg"], 1e-9)
            angle_close(self, out["midheaven_tropical"], ref["mc_tropical_deg"], 1e-9)

    def test_old_ascendant_formula_still_agrees_with_new(self):
        rng = random.Random(5)
        for _ in range(500):
            ramc, lat = rng.uniform(0, 360), rng.uniform(-65, 65)
            angle_close(self, self.angles.ascendant_tropical(ramc, lat, 23.44),
                        P.ascendant_from_ramc(ramc, lat, 23.44), 1e-9)

    def test_angles_selftest_cases_still_pass(self):
        for r in self.angles.verify_formula():
            self.assertTrue(r["ok"])


class StaticWiring(unittest.TestCase):
    FILES = ["api.py", "agent_graph.py", "report_service.py", "astro_service.py", "astro.py", "angles.py",
             "deep.py", "rag/chart_index.py"]

    def test_everything_compiles(self):
        for rel in self.FILES + [f"jyotish/{m}.py" for m in
                                 ("precision", "core", "vargas", "dasha", "strength", "features", "ml",
                                  "traits", "learning", "timing", "insights", "ephem_approx", "synth")]:
            py_compile.compile(os.path.join(ROOT, rel), doraise=True)

    def _src(self, rel):
        with open(os.path.join(ROOT, rel), encoding="utf-8") as fh:
            return fh.read()

    def test_api_wiring(self):
        s = self._src("api.py")
        tree = ast.parse(s)
        chat_req = next(n for n in ast.walk(tree) if isinstance(n, ast.ClassDef) and n.name == "ChatRequest")
        fields = [t.target.id for t in chat_req.body if isinstance(t, ast.AnnAssign)]
        self.assertIn("chart_id", fields)
        self.assertIn("rag_grounded_message(request.message, request.chart_id)", s)
        self.assertIn('@app.post("/api/trait-feedback"', s)
        self.assertIn("learning.retrain_throttled()", s)

    def test_agent_wiring(self):
        s = self._src("agent_graph.py")
        self.assertIn("def report_lookup(", s)
        self.assertIn("        report_lookup,\n", s)               # in the tool list
        self.assertIn('"report_lookup",', s)                 # and in the duplicate-name set
        self.assertIn("def rag_grounded_message(message: str, chart_id: str | None = None)", s)

    def test_service_wiring(self):
        s = self._src("astro_service.py")
        self.assertIn("deep.attach(chart)", s)
        self.assertIn("apparent_sidereal_and_obliquity", s)
        r = self._src("report_service.py")
        self.assertIn("deep.markdown_section", r)
        self.assertIn("chart_index.register", r)

    def test_frontend_sends_chart_id(self):
        s = self._src("web/demo.html")
        self.assertIn("chart_id: chartId", s)
        self.assertIn("/api/trait-feedback", s)

    def test_seed_file_is_gitignored(self):
        g = self._src(".gitignore")
        self.assertIn("ml_data/*.local.json", g)


if __name__ == "__main__":
    unittest.main()
