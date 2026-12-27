#!/usr/bin/env python3
import argparse
import os
import sys
import time
import unittest
from unittest import mock

os.environ.setdefault("MINIMAX_CDP_PORT", "9227")
sys.path.insert(0, os.path.dirname(__file__))
import minimax_bridge as bridge


class FakeUI:
    def __init__(self, text="", busy=False, send_div=True):
        self.text = text
        self.busy = busy
        self.send_div = send_div
        self.events = []
        self.appended = []
        self.replaced = []
        self.spawned = []
        self.existing_calls = 0

    def state(self):
        self.events.append("state")
        return {
            "composer_len": len(self.text.strip()),
            "busy": self.busy,
            "send_div": self.send_div,
            "sessions": [],
        }

    def composer_text(self):
        self.events.append("composer_text")
        return self.text.strip()

    def inject_append(self, text):
        self.events.append("append")
        self.appended.append(text)
        left = self.text.strip()
        sep = bridge.RESIDUAL_SEP if len(left) > 1 else ""
        self.text = left + sep + text
        return "INJ=" + str(len(self.text.strip()))

    def inject_replace(self, text):
        self.events.append("replace")
        self.replaced.append(text)
        self.text = text
        return "INJ=" + str(len(self.text.strip()))

    def click_send_js(self):
        self.events.append("click_js")
        if not self.busy and self.send_div:
            self.text = ""
            return True
        return False

    def send_existing(self):
        self.events.append("send_existing")
        self.existing_calls += 1
        self.text = ""
        return True

    def click_send(self):
        self.events.append("click_pointer")
        return False

    def focus_composer(self):
        self.events.append("focus")
        return True

    def press_enter(self):
        self.events.append("enter")
        return False

    def spawn_watcher(self, key, timeout_s=1800):
        self.events.append("watcher")
        self.spawned.append((key, timeout_s))

    def run_js(self, expr, timeout=45):
        self.events.append("run_js")
        return True


class MiniMaxBridgeSendTests(unittest.TestCase):
    def run_send(self, ui, text, draft=False, wait=180):
        patches = [
            mock.patch.object(bridge, "ensure_cdp", return_value=True),
            mock.patch.object(bridge, "_state", side_effect=ui.state),
            mock.patch.object(bridge, "composer_text", side_effect=ui.composer_text),
            mock.patch.object(bridge, "inject_append", side_effect=ui.inject_append),
            mock.patch.object(bridge, "inject_replace", side_effect=ui.inject_replace),
            mock.patch.object(bridge, "click_send_js", side_effect=ui.click_send_js),
            mock.patch.object(bridge, "send_existing", side_effect=ui.send_existing),
            mock.patch.object(bridge, "click_send", side_effect=ui.click_send),
            mock.patch.object(bridge, "focus_composer", side_effect=ui.focus_composer),
            mock.patch.object(bridge, "press_enter", side_effect=ui.press_enter),
            mock.patch.object(bridge, "spawn_watcher", side_effect=ui.spawn_watcher),
            mock.patch.object(bridge, "run_js", side_effect=ui.run_js),
            mock.patch.object(time, "sleep", return_value=None),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        args = argparse.Namespace(text=text, session=None, wait=wait, draft=draft)
        return bridge.cmd_send(args)

    def test_busy_with_residual_merges_then_replaces(self):
        ui = FakeUI(text="上一单待命句", busy=True, send_div=False)
        rc = self.run_send(ui, "新单正文")
        self.assertEqual(rc, 0)
        merged = "上一单待命句" + bridge.RESIDUAL_SEP + "新单正文"
        self.assertEqual(ui.text, merged)
        self.assertEqual(ui.replaced, [merged], "busy 有残留必须清框重注入完整合并文本")
        self.assertEqual(ui.appended, [], "busy 有残留不得走 append 旧路径")
        self.assertEqual(ui.events[:3], ["state", "composer_text", "replace"],
                         "必须先只读探测状态/残留，再执行合并替换")
        self.assertEqual(ui.spawned[0][0], "新单正文")

    def test_busy_empty_composer_keeps_direct_path(self):
        ui = FakeUI(text="", busy=True, send_div=False)
        rc = self.run_send(ui, "空框新单")
        self.assertEqual(rc, 0)
        self.assertEqual(ui.text, "空框新单")
        self.assertEqual(ui.appended, ["空框新单"])
        self.assertEqual(ui.replaced, [])

    def test_idle_empty_composer_keeps_existing_path(self):
        ui = FakeUI(text="", busy=False, send_div=True)
        rc = self.run_send(ui, "闲时新单")
        self.assertEqual(rc, 0)
        self.assertEqual(ui.appended, ["闲时新单"])
        self.assertEqual(ui.replaced, [])
        self.assertIn("click_js", ui.events)
        self.assertEqual(ui.spawned, [])

    def test_idle_with_residual_keeps_send_existing_path(self):
        ui = FakeUI(text="旧残单", busy=False, send_div=True)
        rc = self.run_send(ui, "闲时新单")
        self.assertEqual(rc, 0)
        self.assertEqual(ui.existing_calls, 1, "闲时有残留先走既有 send_existing 自愈")
        self.assertEqual(ui.replaced, [])
        self.assertEqual(ui.appended, ["闲时新单"])
        self.assertEqual(ui.spawned, [])

    def test_draft_does_not_merge_or_clear(self):
        ui = FakeUI(text="旧草稿残留", busy=True, send_div=False)
        rc = self.run_send(ui, "追加草稿", draft=True)
        self.assertEqual(rc, 0)
        self.assertEqual(ui.appended, ["追加草稿"])
        self.assertEqual(ui.replaced, [])
        self.assertEqual(ui.text, "旧草稿残留" + bridge.RESIDUAL_SEP + "追加草稿")
        self.assertEqual(ui.spawned, [])

    def test_busy_residual_read_failure_is_fail_closed(self):
        ui = FakeUI(text="旧残单", busy=True, send_div=False)
        ui.composer_text = lambda: None
        rc = self.run_send(ui, "新单正文")
        self.assertEqual(rc, 5)
        self.assertEqual(ui.text, "旧残单", "读取失败不得清框/注入")
        self.assertEqual(ui.appended, [])
        self.assertEqual(ui.replaced, [])
        self.assertEqual(ui.spawned, [])

    def test_merge_residual_text_pure(self):
        self.assertEqual(bridge.merge_residual_text("上一单", "本单"), "上一单\n\n——\n\n本单")
        self.assertEqual(bridge.merge_residual_text("", "本单"), "本单")
        self.assertEqual(bridge.merge_residual_text(" ", "本单"), "本单")

    def test_replace_js_selects_all_before_insert(self):
        with mock.patch.object(bridge, "run_js", return_value="INJ=4") as run_js:
            self.assertEqual(bridge.inject_replace("合并正文"), "INJ=4")
        expr = run_js.call_args.args[0]
        self.assertIn("selectNodeContents", expr)
        self.assertIn("insertText", expr)
        self.assertNotIn("collapse(false)", expr)

    def test_state_probe_is_read_only_and_detects_stop_button(self):
        with mock.patch.object(bridge, "run_js", return_value={"composer_len": 3, "busy": True, "send_div": False, "sessions": []}) as run_js:
            state = bridge._state()
        expr = run_js.call_args.args[0]
        self.assertEqual(state["busy"], True)
        self.assertIn('div[aria-label="停止生成"]', expr)
        self.assertNotIn("execCommand", expr)
        self.assertNotIn("insertText", expr)

    def test_composer_text_failure_is_none(self):
        with mock.patch.object(bridge, "run_js", return_value="ERR:boom"):
            self.assertIsNone(bridge.composer_text())
        with mock.patch.object(bridge, "run_js", return_value="  旧残单  "):
            self.assertEqual(bridge.composer_text(), "旧残单")


if __name__ == "__main__":
    unittest.main(verbosity=2)
