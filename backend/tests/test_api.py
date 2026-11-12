"""HTTP tests for the API. Skipped automatically if FastAPI isn't installed."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

try:
    from app import main
    from app.main import app
    from fastapi.testclient import TestClient
except ImportError:
    TestClient = None

FIXTURES = Path(__file__).parent / "fixtures"


def load(name):
    return json.loads((FIXTURES / name).read_text())


@unittest.skipIf(TestClient is None, "FastAPI is not installed; run: pip install -r requirements.txt")
class ApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)

    def setUp(self):
        # each test starts with nothing counted and no failed stats tries, as after a restart
        self.guards = mock.patch.multiple(main, COUNT_ONCE=main.guard.Once(1800), VISIT_ONCE=main.guard.Once(21600),
                                          STATS_TRIES=main.guard.Tries(10, 3600))
        self.guards.start()
        self.addCleanup(self.guards.stop)

    def test_hike_pages_sitemap_and_robots(self):
        with tempfile.TemporaryDirectory() as folder:
            hike = {"id": "welch-dickey", "name": "Welch-Dickey Loop", "kind": "summit", "region": "White Mountains",
                    "high_point_ft": 2734, "route": {"profile": [[0, 1000], [4.4, 1100]]}}
            (Path(folder) / "welch-dickey.json").write_text(json.dumps(hike))
            (Path(folder) / "index.json").write_text(json.dumps({"hikes": [{"id": "welch-dickey"}]}))
            with mock.patch.object(main, "HIKES_DIR", Path(folder)), \
                    mock.patch.object(main.guides, "ratings", return_value={"days": [], "missing": 0, "total": 0}):
                page = self.client.get("/?hike=welch-dickey")
                self.assertIn("<title>Welch-Dickey Loop conditions today", page.text)
                self.assertEqual(page.headers["cache-control"], "no-cache")
                self.assertIn("Live Free or Hike: New Hampshire", self.client.get("/?hike=nope").text)
                xml = self.client.get("/sitemap.xml")
                self.assertEqual(xml.headers["content-type"], "application/xml")
                self.assertIn("?hike=welch-dickey", xml.text)
        self.assertIn("Sitemap:", self.client.get("/robots.txt").text)

    def test_widget_is_a_page_others_can_frame(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(main, "HIKES_DIR", Path(folder)):
            page = self.client.get("/widget?hikes=not-built")
        self.assertEqual(page.status_code, 200)
        self.assertIn("No hikes to show", page.text)
        self.assertNotIn("x-frame-options", page.headers)

    def post_trip(self, data):
        return self.client.post("/v1/trips/assess", json=data)

    def test_site_is_served(self):
        with mock.patch.object(main.guides, "ratings", return_value={"days": [], "missing": 0, "total": 0}):
            home = self.client.get("/")
        self.assertEqual(home.status_code, 200)
        self.assertIn("Where to hike", home.text)
        self.assertEqual(home.headers["cache-control"], "no-cache")
        page = self.client.get("/index.html")
        self.assertEqual(page.status_code, 200)
        self.assertIn("Your plan", page.text)
        data = self.client.get("/data/sample-peak.json")
        self.assertEqual(data.status_code, 200)
        script = self.client.get("/app.js", headers={"Accept-Encoding": "gzip"})
        self.assertEqual(script.headers["content-encoding"], "gzip")   # compressed for browsers that accept it
        self.assertEqual(data.json()["peak"]["name"], "Sample Peak")

    def test_weather_for_unknown_hike_is_404(self):
        self.assertEqual(self.client.get("/v1/hikes/no-such-hike/weather").status_code, 404)
        self.assertEqual(self.client.get("/v1/hikes/..%2Fsecrets/weather").status_code, 404)

    def test_weather_outage_is_a_clear_502(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(main, "HIKES_DIR", Path(folder)), \
                mock.patch.object(main.weather, "hike_weather", side_effect=RuntimeError("service down")):
            (Path(folder) / "test-hike.json").write_text("{}")
            response = self.client.get("/v1/hikes/test-hike/weather")
        self.assertEqual(response.status_code, 502)
        self.assertIn("Live weather is unavailable right now", response.json()["detail"])
        self.assertNotIn("service down", response.json()["detail"])   # the service's own error stays in the log

    def test_referrals_count_known_places_only(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(main.referrals, "DB_PATH", Path(folder) / "r.sqlite"):
            picks = json.loads(main.referrals.PICKS_FILE.read_text(encoding="utf-8"))
            area, info = next(iter(picks["areas"].items()))
            ok = self.client.post("/v1/referrals", json={"area": area, "place": info["picks"][0]["name"], "action": "directions"})
            self.assertEqual(ok.status_code, 204)
            unknown = self.client.post("/v1/referrals", json={"area": area, "place": "Made Up Bar", "action": "directions"})
            self.assertEqual(unknown.status_code, 404)
            bad_action = self.client.post("/v1/referrals", json={"area": area, "place": info["picks"][0]["name"], "action": "share"})
            self.assertEqual(bad_action.status_code, 422)

    def test_the_same_click_from_one_connection_counts_once(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(main.referrals, "DB_PATH", Path(folder) / "r.sqlite"), \
                mock.patch.object(main, "HIKES_DIR", Path(folder)):
            (Path(folder) / "cannon.json").write_text("{}")
            for _ in range(5):
                self.assertEqual(self.client.post("/v1/hike-views", json={"hike": "cannon"}).status_code, 204)
                self.assertEqual(self.client.post("/v1/visits", json={"kind": "new"}).status_code, 204)
            other = {"CF-Connecting-IP": "203.0.113.9"}
            self.client.post("/v1/hike-views", json={"hike": "cannon"}, headers=other)
            self.assertEqual(main.visits.hike_report(main.visits.today().strftime("%Y-%m"), Path(folder))[0]["count"], 2)
            self.assertEqual(main.visits.report(1)[0]["new"], 1)

    def test_oversized_requests_are_refused_and_pages_carry_protections(self):
        self.assertEqual(self.client.post("/v1/trips/assess", content=b"x" * (main.MAX_BODY_BYTES + 1),
                                          headers={"Content-Type": "application/json"}).status_code, 413)
        page = self.client.get("/health")
        self.assertEqual(page.headers["x-content-type-options"], "nosniff")
        self.assertEqual(page.headers["x-frame-options"], "SAMEORIGIN")
        self.assertNotIn("x-frame-options", self.client.get("/widget?hikes=not-built").headers)   # made to be framed

    def test_trail_report_clicks_are_counted(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(main.referrals, "DB_PATH", Path(folder) / "r.sqlite"):
            self.assertEqual(self.client.post("/v1/trail-report-clicks", json={"hike": "washington", "action": "read"}).status_code, 204)
            self.assertEqual(self.client.post("/v1/trail-report-clicks", json={"hike": "nowhere", "action": "read"}).status_code, 404)
            self.assertEqual(self.client.post("/v1/trail-report-clicks", json={"hike": "washington", "action": "copy"}).status_code, 422)

    def test_gauge_readings(self):
        reading = {"gauge": "USGS-01075000", "observed_at": None, "flow_cfs": 10.0, "water_temp_f": None}
        with mock.patch.object(main.gauges, "latest", return_value=reading):
            self.assertEqual(self.client.get("/v1/gauges/USGS-01075000").json(), reading)
        with mock.patch.object(main.gauges, "latest", side_effect=KeyError("USGS-1")):
            self.assertEqual(self.client.get("/v1/gauges/USGS-1").status_code, 404)
        with mock.patch.object(main.gauges, "latest", side_effect=OSError("timed out")):
            self.assertEqual(self.client.get("/v1/gauges/USGS-01075000").status_code, 502)
        self.assertEqual(self.client.get("/v1/gauges/..%2Fetc").status_code, 404)

    def test_visits_are_counted(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(main.referrals, "DB_PATH", Path(folder) / "r.sqlite"):
            self.assertEqual(self.client.post("/v1/visits", json={"kind": "returning"}).status_code, 204)
            self.assertEqual(self.client.post("/v1/visits", json={"kind": "bot"}).status_code, 422)
            self.assertEqual(main.visits.report(1)[0]["returning"], 1)

    def test_hike_views_are_counted(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(main.referrals, "DB_PATH", Path(folder) / "r.sqlite"), \
                mock.patch.object(main, "HIKES_DIR", Path(folder)):
            (Path(folder) / "cannon.json").write_text("{}")
            self.assertEqual(self.client.post("/v1/hike-views", json={"hike": "cannon"}).status_code, 204)
            self.assertEqual(self.client.post("/v1/hike-views", json={"hike": "not-built"}).status_code, 404)
            self.assertEqual(main.visits.hike_report(main.visits.today().strftime("%Y-%m"), Path(folder))[0]["count"], 1)

    def test_stats_page_needs_the_key(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(main.referrals, "DB_PATH", Path(folder) / "r.sqlite"):
            with mock.patch.dict("os.environ", {}, clear=False):
                main.os.environ.pop("STATS_KEY", None)
                self.assertEqual(self.client.get("/stats?key=").status_code, 404)
            with mock.patch.dict("os.environ", {"STATS_KEY": "s3cret"}):
                self.assertEqual(self.client.get("/stats?key=wrong").status_code, 404)
                page = self.client.get("/stats?key=s3cret&month=1999-01")
                self.assertEqual(page.status_code, 200)
                self.assertEqual(page.headers["cache-control"], "no-store")
                self.assertEqual(page.headers["referrer-policy"], "no-referrer")
                self.assertIn("Visits by week", page.text)
                for _ in range(10):
                    self.client.get("/stats?key=guess")
                self.assertEqual(self.client.get("/stats?key=s3cret").status_code, 429)   # too many wrong tries

    def test_guide_pages(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(main, "HIKES_DIR", Path(folder)), \
                mock.patch.object(main.guides, "_memo", {}):
            for path in ("/", "/?day=2026-10-31", "/?hike=not-built", "/weekend", "/towns", "/towns/lincoln"):
                page = self.client.get(path)
                self.assertEqual(page.status_code, 200, path)
                self.assertIn("styles.css?v=", page.text)
            self.assertEqual(self.client.get("/towns/nowhere").status_code, 404)
            self.assertEqual(self.client.get("/v1/outlook").json(), {"days": []})
            self.assertIn('data-list="48"', self.client.get("/my48").text)
            self.assertIn('data-list="52"', self.client.get("/my52").text)
            self.assertIn("/towns/gorham", self.client.get("/sitemap.xml").text)
        self.assertEqual(self.client.get("/stats/email?key=wrong").status_code, 404)

    def test_health(self):
        response = self.client.get("/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "ok")

    def test_trip_assessment(self):
        response = self.post_trip(load("trip_request.json"))
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["level"], "FAVORABLE")

    def test_swim_assessment(self):
        response = self.client.post("/v1/swims/assess", json=load("swim_request.json"))
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["level"], "FAVORABLE")

    def test_defaults_are_applied(self):
        data = load("trip_request.json")
        for key in ("alerts", "reports"):
            del data[key]
        for key in ("activity", "tread", "traction", "pace_factor"):
            del data["trip"][key]
        response = self.post_trip(data)
        self.assertEqual(response.status_code, 200, response.text)

    def test_datetime_without_offset_is_rejected(self):
        data = load("trip_request.json")
        data["trip"]["start"] = "2026-07-18T08:00:00"
        self.assertEqual(self.post_trip(data).status_code, 422)

    def test_unknown_surface_is_rejected(self):
        data = load("trip_request.json")
        data["route"]["segments"][0]["surface"] = "lava"
        self.assertEqual(self.post_trip(data).status_code, 422)

    def test_inverted_elevations_are_rejected(self):
        data = load("trip_request.json")
        data["route"]["segments"][0]["elev_high_ft"] = 900
        self.assertEqual(self.post_trip(data).status_code, 422)

    def test_probability_out_of_range_is_rejected(self):
        data = load("trip_request.json")
        data["forecast"]["hours"][0]["precip_prob"] = 1.5
        self.assertEqual(self.post_trip(data).status_code, 422)

    def test_route_needs_segments(self):
        data = load("trip_request.json")
        data["route"]["segments"] = []
        self.assertEqual(self.post_trip(data).status_code, 422)


if __name__ == "__main__":
    unittest.main()
