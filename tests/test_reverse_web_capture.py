"""Перехват веб-клиента: по умолчанию сохраняются обезличенные записи без секретов."""
import json
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "skills" / "reverse" / "reverse-lab" / "scripts" / "web-capture.js"

FRAMES = [
    {"dir": "sent", "url": "wss://goloom.example.test/join", "data": json.dumps({
        "uid": "u-1", "hello": {"credentials": "MARKER-CREDENTIAL", "participantId": "MARKER-PEER", "roomId": "MARKER-ROOM",
                                "participantMeta": {"name": "MARKER-NAME"}, "sendAudio": True, "sendVideo": True, "sendSharing": False,
                                "capabilitiesOffer": {"offerAnswerMode": ["SEPARATE"]}}})},
    {"dir": "recv", "url": "wss://goloom.example.test/join", "data": json.dumps({
        "uid": "u-2", "serverHello": {"capabilitiesAnswer": {"offerAnswerMode": "SEPARATE"}, "sessionSecret": "MARKER-SECRET",
                                      "rtcConfiguration": {"iceServers": [{"urls": ["turn:turn.example.test:443?transport=tcp"], "username": "MARKER-TURN-USER", "credential": "MARKER-TURN-PASS"}]}}})},
    {"dir": "sent", "url": "wss://goloom.example.test/join", "data": json.dumps({
        "uid": "u-3", "webrtcIceCandidate": {"candidate": "candidate:1 1 udp 1 203.0.113.7 5000 typ host generation 0 ufrag MARKER-UFRAG",
                                             "sdpMid": "0", "sdpMlineIndex": 0, "target": "PUBLISHER", "pcSeq": 1}})},
    {"dir": "sent", "url": "wss://goloom.example.test/join", "data": json.dumps({
        "uid": "u-4", "publisherSdpOffer": {"pcSeq": 1, "sdp": "v=0\r\na=ice-pwd:MARKER-PWD\r\nm=audio 9 UDP/TLS/RTP/SAVPF 111\r\na=mid:0\r\na=sendonly\r\n",
                                            "tracks": [{"kind": "AUDIO", "mid": "0", "priority": 0, "label": "MARKER-DEVICE"}]}})},
    {"dir": "recv", "url": "wss://push.example.test/v2", "data": "MARKER-BINARY-\u0000\u0001"},
]

MARKERS = ["MARKER-CREDENTIAL", "MARKER-PEER", "MARKER-ROOM", "MARKER-NAME", "MARKER-SECRET", "MARKER-TURN-USER", "MARKER-TURN-PASS",
           "MARKER-UFRAG", "MARKER-PWD", "MARKER-DEVICE", "MARKER-BINARY", "203.0.113.7", "5000"]


@unittest.skipUnless(shutil.which("node"), "нужен Node.js")
class WebCaptureTest(unittest.TestCase):
    def redact(self) -> list[dict]:
        driver = "const { redact } = require(process.argv[1]); console.log(JSON.stringify(JSON.parse(process.argv[2]).map((f) => redact(f.dir, f.url, f.data))));"
        process = subprocess.run(["node", "-e", driver, str(SCRIPT), json.dumps(FRAMES)], capture_output=True, text=True, timeout=60)
        self.assertEqual(process.returncode, 0, process.stderr)
        return json.loads(process.stdout)

    def test_default_records_are_redacted(self):
        text = json.dumps(self.redact(), ensure_ascii=False)
        for marker in MARKERS:
            self.assertNotIn(marker, text)

    def test_kinds_order_and_allowed_fields_are_kept(self):
        records = self.redact()
        self.assertEqual([(r["dir"], r["kind"]) for r in records],
                         [("sent", "hello"), ("recv", "serverHello"), ("sent", "webrtcIceCandidate"), ("sent", "publisherSdpOffer"), ("recv", "не JSON")])
        self.assertEqual(records[0]["view"]["sendAudio"], True)
        self.assertEqual(records[0]["view"]["capabilitiesOffer"], ["offerAnswerMode"])
        self.assertEqual(records[1]["view"]["iceHosts"], [["turn.example.test"]])
        self.assertEqual(records[2]["view"], {"target": "PUBLISHER", "pcSeq": 1, "sdpMid": "0", "sdpMlineIndex": 0, "type": "host"})
        self.assertEqual(records[3]["view"]["tracks"], [{"kind": "AUDIO", "mid": "0", "priority": 0}])
        self.assertIn("a=sendonly", records[3]["view"]["sdp"])
        self.assertNotIn("ice-pwd", text_of(records[3]["view"]["sdp"]))
        self.assertEqual(records[4]["host"], "push.example.test")

    def test_unknown_kind_keeps_only_field_names(self):
        driver = "const { redact } = require(process.argv[1]); console.log(JSON.stringify(redact('recv', 'wss://h/join', JSON.stringify({uid: 'u', futureKind: {secret: 'MARKER-X', n: 1}}))));"
        process = subprocess.run(["node", "-e", driver, str(SCRIPT)], capture_output=True, text=True, timeout=60)
        record = json.loads(process.stdout)
        self.assertEqual(record["view"], {"keys": ["secret", "n"]})
        self.assertNotIn("MARKER-X", process.stdout)


def text_of(lines: list[str]) -> str:
    return "\n".join(lines)


if __name__ == "__main__":
    unittest.main()
