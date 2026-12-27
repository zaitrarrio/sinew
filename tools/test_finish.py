"""Pod lifecycle of finish.py, with a stand-in for fastvideo-rs's launcher. Spends nothing."""
import os, pathlib, stat, sys, tempfile, unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import finish

LAUNCHER = """#!/usr/bin/env bash
echo "$1 $2 cap=$FV_POD_CAP_S usd=$RUNPOD_GPU_MAX_DPH volume=$RUNPOD_VOLUME_ID config=$FV_SERVE_CONFIG" >> "$LOG"
case "$1:$MODE" in
  up:refused) echo "over the price cap" >&2; exit 1 ;;
  up:*) echo "pod123 fvk-secret" ;;
  down:sticky) [ "$(grep -c '^down' "$LOG")" -ge 2 ] ;;
esac
"""


class PodTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.repo = pathlib.Path(temp.name)
        script = self.repo / "scripts/serve/runpod-pod.sh"
        script.parent.mkdir(parents=True)
        script.write_text(LAUNCHER)
        script.chmod(script.stat().st_mode | stat.S_IEXEC)
        self.log = self.repo / "log"
        self.enterContext(mock.patch.dict(os.environ, RUNPOD_API_KEY="k", LOG=str(self.log), MODE=""))
        self.enterContext(mock.patch.object(finish.time, "sleep"))
        self.ping = self.enterContext(mock.patch.object(finish.urllib.request, "urlopen"))
        self.ping.return_value.__enter__.return_value.status = 200

    def calls(self):
        return [line.split()[0] for line in self.log.read_text().splitlines()] if self.log.exists() else []

    def test_pod_is_deleted_after_success(self):
        with finish.Pod(self.repo, 45) as server:
            self.assertEqual((server.base, server.key), ("https://pod123-8000.proxy.runpod.net", "fvk-secret"))
        self.assertEqual(self.calls(), ["up", "down"])
        self.assertIn("cap=2700 usd=2.6 volume=bz0ofkfx45 config=runpod-h3-ref2v.toml", self.log.read_text())

    def test_pod_is_deleted_when_the_job_fails_or_is_interrupted(self):
        for error in (finish.Failure, KeyboardInterrupt):
            self.log.unlink(missing_ok=True)
            with self.assertRaises(error), finish.Pod(self.repo, 45):
                raise error("stop")
            self.assertEqual(self.calls(), ["up", "down"])

    def test_pod_is_deleted_when_the_model_never_loads(self):
        self.ping.side_effect = finish.urllib.error.URLError("502")
        clock = iter(range(0, 10_000_000, 400))
        with mock.patch.object(finish.time, "monotonic", lambda: next(clock)):
            with self.assertRaises(finish.Failure), finish.Pod(self.repo, 45):
                self.fail("the pod was never ready")
        self.assertEqual(self.calls(), ["up", "down"])

    def test_a_failed_delete_is_retried(self):
        with mock.patch.dict(os.environ, MODE="sticky"):
            with finish.Pod(self.repo, 45):
                pass
        self.assertEqual(self.calls(), ["up", "down", "down"])

    def test_nothing_is_deleted_when_nothing_was_created(self):
        with mock.patch.dict(os.environ, MODE="refused"):
            with self.assertRaises(finish.Failure), finish.Pod(self.repo, 45):
                self.fail("no pod exists")
        self.assertEqual(self.calls(), ["up"])

    def test_missing_key_or_checkout_is_reported_before_renting(self):
        with self.assertRaisesRegex(finish.Failure, "FV_REPO"):
            finish.Pod(self.repo / "nowhere", 45)
        with mock.patch.dict(os.environ, RUNPOD_API_KEY=""), self.assertRaisesRegex(finish.Failure, "RUNPOD_API_KEY"):
            finish.Pod(self.repo, 45)


if __name__ == "__main__":
    unittest.main()
