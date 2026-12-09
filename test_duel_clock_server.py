#!/usr/bin/env python3
"""Tests for duel_clock_server.py rotation logic and game flow."""

import json
import sys
import threading
import time
import unittest
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer

sys.path.insert(0, ".")
import duel_clock_server as srv


class TestNowMs(unittest.TestCase):
    def setUp(self):
        self._orig_mock = srv._mock_time

    def tearDown(self):
        srv._mock_time = self._orig_mock

    def test_returns_int(self):
        srv._mock_time = None
        val = srv.now_ms()
        self.assertIsInstance(val, int)

    def test_uses_mock(self):
        srv._mock_time = 12345
        self.assertEqual(srv.now_ms(), 12345)

    def test_increases(self):
        srv._mock_time = None
        a = srv.now_ms()
        time.sleep(0.01)
        b = srv.now_ms()
        self.assertGreaterEqual(b, a)


class TestMakePuzzle(unittest.TestCase):
    def setUp(self):
        self._orig_mock = srv._mock_time
        srv._mock_time = None

    def tearDown(self):
        srv._mock_time = self._orig_mock

    def test_structure(self):
        p = srv.make_puzzle()
        self.assertIn("shapeType", p)
        self.assertIn("color", p)
        self.assertIn("missingIndex", p)
        self.assertIn("choices", p)
        self.assertIn("correctIndex", p)
        self.assertIn("rotationIndex", p)
        self.assertIn("rotationStartedAt", p)

    def test_choices_count(self):
        p = srv.make_puzzle()
        self.assertEqual(len(p["choices"]), srv.NUM_CHOICES)

    def test_missing_index_range(self):
        for _ in range(50):
            p = srv.make_puzzle()
            self.assertIn(p["missingIndex"], [0, 1, 2, 3])

    def test_rotation_index_starts_zero(self):
        p = srv.make_puzzle()
        self.assertEqual(p["rotationIndex"], 0)

    def test_rotation_started_at_is_recent(self):
        p = srv.make_puzzle()
        self.assertGreaterEqual(p["rotationStartedAt"], srv.now_ms() - 100)

    def test_correct_index_valid(self):
        p = srv.make_puzzle()
        self.assertIn(p["correctIndex"], range(srv.NUM_CHOICES))

    def test_correct_piece_matches_missing(self):
        p = srv.make_puzzle()
        correct_choice = p["choices"][p["correctIndex"]]
        self.assertEqual(correct_choice["shapeType"], p["shapeType"])


class TestGetCurrentMissingIndex(unittest.TestCase):
    def setUp(self):
        self._orig_mock = srv._mock_time
        self.base_time = 1000000
        srv._mock_time = self.base_time

    def tearDown(self):
        srv._mock_time = self._orig_mock

    def test_returns_none_for_none(self):
        self.assertIsNone(srv.get_current_missing_index(None))

    def test_returns_none_for_empty(self):
        self.assertIsNone(srv.get_current_missing_index({}))

    def test_at_start_returns_missing_index(self):
        puzzle = {"shapeType": "square", "missingIndex": 2, "rotationIndex": 0, "rotationStartedAt": self.base_time}
        srv._mock_time = self.base_time
        self.assertEqual(srv.get_current_missing_index(puzzle), 2)

    def test_after_one_rotation(self):
        puzzle = {"shapeType": "square", "missingIndex": 0, "rotationIndex": 0, "rotationStartedAt": self.base_time}
        srv._mock_time = self.base_time + 2000
        self.assertEqual(srv.get_current_missing_index(puzzle), 1)

    def test_after_two_rotations(self):
        puzzle = {"shapeType": "square", "missingIndex": 0, "rotationIndex": 0, "rotationStartedAt": self.base_time}
        srv._mock_time = self.base_time + 4000
        self.assertEqual(srv.get_current_missing_index(puzzle), 2)

    def test_after_three_rotations(self):
        puzzle = {"shapeType": "square", "missingIndex": 0, "rotationIndex": 0, "rotationStartedAt": self.base_time}
        srv._mock_time = self.base_time + 6000
        self.assertEqual(srv.get_current_missing_index(puzzle), 3)

    def test_after_four_rotations_cycles(self):
        puzzle = {"shapeType": "square", "missingIndex": 0, "rotationIndex": 0, "rotationStartedAt": self.base_time}
        srv._mock_time = self.base_time + 8000
        self.assertEqual(srv.get_current_missing_index(puzzle), 0)

    def test_wraps_correctly_from_nonzero_missing(self):
        puzzle = {"shapeType": "square", "missingIndex": 3, "rotationIndex": 0, "rotationStartedAt": self.base_time}
        srv._mock_time = self.base_time + 2000
        self.assertEqual(srv.get_current_missing_index(puzzle), 0)

    def test_interior_rotation_count(self):
        puzzle = {"shapeType": "square", "missingIndex": 1, "rotationIndex": 0, "rotationStartedAt": self.base_time}
        srv._mock_time = self.base_time + 3000
        self.assertEqual(srv.get_current_missing_index(puzzle), 2)

    def test_with_nonzero_rotation_index(self):
        puzzle = {"shapeType": "square", "missingIndex": 0, "rotationIndex": 2, "rotationStartedAt": self.base_time}
        srv._mock_time = self.base_time + 2000
        self.assertEqual(srv.get_current_missing_index(puzzle), 3)

    def test_triangle_does_not_rotate(self):
        puzzle = {"shapeType": "triangle", "missingIndex": 3, "rotationIndex": 0, "rotationStartedAt": self.base_time}
        srv._mock_time = self.base_time + 100000
        self.assertEqual(srv.get_current_missing_index(puzzle), 3)


class TestGameFlow(unittest.TestCase):
    def setUp(self):
        self._orig_mock = srv._mock_time
        srv._mock_time = None
        srv.STATE = srv.default_state()
        srv.LOCK = threading.Lock()

    def tearDown(self):
        srv._mock_time = self._orig_mock

    def test_initial_state(self):
        s = srv.snapshot()
        self.assertEqual(s["status"], "claiming")
        self.assertIsNone(s["activePlayer"])
        self.assertIsNone(s["puzzle"])
        self.assertEqual(s["p1Misses"], 0)
        self.assertEqual(s["p2Misses"], 0)
        self.assertEqual(s["penaltyMs"], srv.WRONG_PENALTY_MS)

    def test_join_p1(self):
        result, _ = srv.do_join()
        s = srv.snapshot()
        self.assertTrue(s["p1Taken"])
        self.assertFalse(s["p2Taken"])

    def test_join_p2(self):
        srv.do_join()
        result, _ = srv.do_join()
        s = srv.snapshot()
        self.assertTrue(s["p1Taken"])
        self.assertTrue(s["p2Taken"])
        self.assertEqual(s["status"], "ready")

    def test_start_requires_both_joined(self):
        result, code = srv.do_start()
        self.assertEqual(code, 409)
        self.assertEqual(result["error"], "not_ready")

    def test_start_creates_puzzle(self):
        srv.do_join()
        srv.do_join()
        result, _ = srv.do_start()
        self.assertIsNotNone(result["puzzle"])
        self.assertEqual(result["status"], "active")
        # correctIndex should NOT be in the snapshot puzzle
        self.assertNotIn("correctIndex", result["puzzle"])

    def test_correct_answer_switches_turn(self):
        srv.do_join()
        srv.do_join()
        start_state = srv.do_start()[0]
        puzzle = start_state["puzzle"]
        current_missing = srv.get_current_missing_index(puzzle)
        # Find a choice that matches currentMissingIndex
        matching_choices = [
            i for i, c in enumerate(puzzle["choices"])
            if c["pieceIndex"] == current_missing and c["shapeType"] == puzzle["shapeType"]
        ]
        self.assertTrue(len(matching_choices) > 0, "No matching choice found")
        correct_slot = matching_choices[0]
        result, _ = srv.do_answer("p1", correct_slot)
        self.assertEqual(result["activePlayer"], "p2")
        self.assertEqual(result["status"], "active")

    def test_wrong_answer_penalizes_and_same_player_continues(self):
        srv.do_join()
        srv.do_join()
        start_state = srv.do_start()[0]
        puzzle = start_state["puzzle"]
        current_missing = srv.get_current_missing_index(puzzle)
        # Find a choice that does NOT match currentMissingIndex
        wrong_choices = [
            i for i, c in enumerate(puzzle["choices"])
            if c["pieceIndex"] != current_missing or c["shapeType"] != puzzle["shapeType"]
        ]
        self.assertTrue(len(wrong_choices) > 0, "No wrong choice found")
        wrong_idx = wrong_choices[0]
        p1_before = srv.STATE["p1RemainingMs"]
        result, _ = srv.do_answer("p1", wrong_idx)
        p1_remaining = result["p1RemainingMs"]
        # Should have been penalized (remaining time decreased by at least 2000ms)
        self.assertLess(p1_remaining, p1_before - 1000)
        self.assertEqual(result["activePlayer"], "p1")

    def test_non_integer_choice_counts_as_wrong(self):
        srv.do_join()
        srv.do_join()
        puzzle = srv.do_start()[0]["puzzle"]
        current_missing = srv.get_current_missing_index(puzzle)
        right = next(i for i, c in enumerate(puzzle["choices"])
                     if c["pieceIndex"] == current_missing and c["shapeType"] == puzzle["shapeType"])
        result, _ = srv.do_answer("p1", float(right))
        self.assertEqual(result["activePlayer"], "p1")
        self.assertEqual(result["p1Misses"], 1)

    def test_answer_when_not_active_player(self):
        srv.do_join()
        srv.do_join()
        srv.do_start()
        result, code = srv.do_answer("p2", 0)
        self.assertEqual(code, 409)

    def test_answer_when_no_puzzle(self):
        srv.STATE = srv.default_state()
        result, code = srv.do_answer("p1", 0)
        self.assertEqual(code, 200)
        self.assertIsNone(result["puzzle"])

    def test_answer_wrong_choice_same_player_continues(self):
        srv.do_join()
        srv.do_join()
        start_state = srv.do_start()[0]
        puzzle = start_state["puzzle"]
        current_missing = srv.get_current_missing_index(puzzle)
        # Find a choice that does NOT match currentMissingIndex
        wrong_choices = [
            i for i, c in enumerate(puzzle["choices"])
            if c["pieceIndex"] != current_missing or c["shapeType"] != puzzle["shapeType"]
        ]
        self.assertTrue(len(wrong_choices) > 0, "No wrong choice found")
        wrong_idx = wrong_choices[0]
        result, _ = srv.do_answer("p1", wrong_idx)
        self.assertEqual(result["activePlayer"], "p1")

    def test_answer_correct_with_rotation(self):
        """Test that answer validation uses currentMissingIndex, not missingIndex."""
        srv.do_join()
        srv.do_join()
        srv.do_start()
        puzzle = srv.STATE["puzzle"]
        missing_idx = puzzle["missingIndex"]
        # currentMissingIndex at start equals missingIndex
        current_missing = srv.get_current_missing_index(puzzle)
        self.assertEqual(current_missing, missing_idx)
        # Find a choice that matches currentMissingIndex
        matching_choices = [
            i for i, c in enumerate(puzzle["choices"])
            if c["pieceIndex"] == current_missing and c["shapeType"] == puzzle["shapeType"]
        ]
        if matching_choices:
            correct_slot = matching_choices[0]
            result, _ = srv.do_answer("p1", correct_slot)
            self.assertEqual(result["activePlayer"], "p2")

    def _find_wrong_choice(self, puzzle):
        current_missing = srv.get_current_missing_index(puzzle)
        wrong_choices = [
            i for i, c in enumerate(puzzle["choices"])
            if c["pieceIndex"] != current_missing or c["shapeType"] != puzzle["shapeType"]
        ]
        self.assertTrue(len(wrong_choices) > 0, "No wrong choice found")
        return wrong_choices[0]

    def test_wrong_answer_increments_miss_counter(self):
        srv.do_join()
        srv.do_join()
        start_state = srv.do_start()[0]
        wrong_idx = self._find_wrong_choice(start_state["puzzle"])
        result, _ = srv.do_answer("p1", wrong_idx)
        self.assertEqual(result["p1Misses"], 1)
        self.assertEqual(result["p2Misses"], 0)
        wrong_idx = self._find_wrong_choice(result["puzzle"])
        result, _ = srv.do_answer("p1", wrong_idx)
        self.assertEqual(result["p1Misses"], 2)

    def test_correct_answer_does_not_increment_miss_counter(self):
        srv.do_join()
        srv.do_join()
        start_state = srv.do_start()[0]
        puzzle = start_state["puzzle"]
        current_missing = srv.get_current_missing_index(puzzle)
        matching = [
            i for i, c in enumerate(puzzle["choices"])
            if c["pieceIndex"] == current_missing and c["shapeType"] == puzzle["shapeType"]
        ]
        self.assertTrue(len(matching) > 0, "No matching choice found")
        result, _ = srv.do_answer("p1", matching[0])
        self.assertEqual(result["p1Misses"], 0)
        self.assertEqual(result["p2Misses"], 0)

    def test_new_game_resets_miss_counters(self):
        srv.do_join()
        srv.do_join()
        start_state = srv.do_start()[0]
        wrong_idx = self._find_wrong_choice(start_state["puzzle"])
        srv.do_answer("p1", wrong_idx)
        self.assertEqual(srv.STATE["p1Misses"], 1)
        # force the game over so /new actually resets
        srv.STATE["p1RemainingMs"] = 0
        srv.do_new()
        s = srv.snapshot()
        self.assertEqual(s["status"], "claiming")
        self.assertEqual(s["p1Misses"], 0)
        self.assertEqual(s["p2Misses"], 0)


class TestHttpEndpoints(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        srv.STATE = srv.default_state()
        srv._mock_time = None
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), srv.Handler)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        time.sleep(0.1)

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def _get(self, path):
        conn = HTTPConnection("127.0.0.1", self.port)
        conn.request("GET", path)
        resp = conn.getresponse()
        data = resp.read()
        conn.close()
        if not data:
            return {"error": "empty_response"}
        try:
            return json.loads(data)
        except json.JSONDecodeError:
            return {"error": "non_json_response", "status": resp.status}

    def _post(self, path, body=None):
        conn = HTTPConnection("127.0.0.1", self.port)
        payload = json.dumps(body or {})
        conn.request("POST", path, payload, {"Content-Type": "application/json"})
        resp = conn.getresponse()
        data = resp.read()
        conn.close()
        return json.loads(data)

    def test_get_state(self):
        s = self._get("/state")
        self.assertIn("status", s)
        self.assertIn("serverNow", s)
        self.assertIn("penaltyMs", s)
        self.assertIn("p1Misses", s)
        self.assertIn("p2Misses", s)

    def test_get_unknown_path(self):
        s = self._get("/nonexistent")
        # Server returns 404, which may be empty or have error
        self.assertTrue("error" in s or s.get("error") == "empty_response")

    def test_join_and_start(self):
        srv.STATE = srv.default_state()
        p1 = self._post("/join", {})
        self._post("/join", {})
        result = self._post("/start", {"token": p1["yourToken"]})
        self.assertIn("puzzle", result)
        self.assertEqual(result["status"], "active")


class TestNetworkProtections(unittest.TestCase):
    """Player tokens, JSON-only POSTs, the Host check and response headers."""

    @classmethod
    def setUpClass(cls):
        srv._mock_time = None
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), srv.Handler)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        srv.STATE = srv.default_state()

    def request(self, method, path, body=None, host=None, ctype="application/json", raw=None):
        conn = HTTPConnection("127.0.0.1", self.port)
        headers = {"Host": host or "127.0.0.1:%d" % self.port}
        data = raw if raw is not None else (None if body is None else json.dumps(body).encode())
        if data is not None:
            headers["Content-Type"] = ctype
            headers["Content-Length"] = str(len(data))
        conn.request(method, path, body=data, headers=headers)
        resp = conn.getresponse()
        payload = resp.read()
        conn.close()
        try:
            return resp.status, json.loads(payload), resp
        except ValueError:
            return resp.status, payload, resp

    def join_both(self):
        _, p1, _ = self.request("POST", "/join", {})
        _, p2, _ = self.request("POST", "/join", {})
        return p1["yourToken"], p2["yourToken"]

    def test_tokens_are_issued_and_never_in_state(self):
        t1, t2 = self.join_both()
        self.assertNotEqual(t1, t2)
        _, state, _ = self.request("GET", "/state")
        text = json.dumps(state)
        self.assertNotIn(t1, text)
        self.assertNotIn(t2, text)
        self.assertNotIn("Token", text)

    def test_actions_need_a_valid_token(self):
        t1, _ = self.join_both()
        for path, body in [("/start", {}), ("/start", {"token": "forged"}),
                           ("/answer", {"choice": 0}), ("/answer", {"role": "p1", "choice": 0}),
                           ("/new", {"token": ""})]:
            status, result, _ = self.request("POST", path, body)
            self.assertEqual((status, result.get("error")), (403, "bad_token"), (path, body))
        self.assertEqual(self.request("POST", "/start", {"token": t1})[0], 200)

    def test_seat_comes_from_token_not_claimed_role(self):
        t1, t2 = self.join_both()
        self.request("POST", "/start", {"token": t1})          # p1 moves first
        # p2 claiming to be p1 still answers as p2: not their turn
        status, result, _ = self.request("POST", "/answer", {"token": t2, "role": "p1", "choice": 0})
        self.assertEqual((status, result.get("error")), (409, "not_your_turn"))
        self.assertEqual(srv.STATE["p1Misses"], 0)

    def test_each_game_has_its_own_id(self):
        _, first, _ = self.request("POST", "/join", {})
        self.assertTrue(first["gameId"])
        srv.STATE["status"] = "gameover"
        _, after, _ = self.request("POST", "/new", {"token": first["yourToken"]})
        self.assertNotEqual(after["gameId"], first["gameId"])

    def test_new_game_invalidates_old_tokens(self):
        t1, t2 = self.join_both()
        srv.STATE["status"] = "gameover"
        self.assertEqual(self.request("POST", "/new", {"token": t2})[0], 200)
        self.assertEqual(self.request("POST", "/start", {"token": t1})[0], 403)

    def test_json_only_and_size_limit(self):
        status, result, _ = self.request("POST", "/join", raw=b"{}", ctype="text/plain")
        self.assertEqual((status, result["error"]), (415, "json_only"))
        status, result, _ = self.request("POST", "/join", {"pad": "x" * 2000})
        self.assertEqual((status, result["error"]), (413, "too_large"))
        status, result, _ = self.request("POST", "/join", raw=b"[1]")
        self.assertEqual((status, result["error"]), (400, "bad_json"))
        self.assertFalse(srv.STATE["p1Taken"])

    def test_other_host_names_refused(self):
        for method, path in [("GET", "/"), ("GET", "/state"), ("POST", "/join")]:
            status, result, _ = self.request(method, path, {} if method == "POST" else None,
                                             host="attacker.example")
            self.assertEqual((status, result.get("error")), (403, "bad_host"), path)
        self.assertFalse(srv.STATE["p1Taken"])

    def test_host_allowed(self):
        for h in ["127.0.0.1", "192.168.1.5:8765", "[::1]:8765", "::1", "localhost:8765"]:
            self.assertTrue(srv.host_allowed(h), h)
        for h in [None, "", "evil.example", "127.0.0.1.evil.example:8765"]:
            self.assertFalse(srv.host_allowed(h), h)

    def test_security_headers(self):
        _, _, resp = self.request("GET", "/")
        self.assertIn("frame-ancestors 'none'", resp.getheader("Content-Security-Policy"))
        self.assertEqual(resp.getheader("X-Content-Type-Options"), "nosniff")
        self.assertEqual(resp.getheader("X-Frame-Options"), "DENY")
        _, _, resp = self.request("GET", "/state")
        self.assertEqual(resp.getheader("Cache-Control"), "no-store")


if __name__ == "__main__":
    unittest.main()
