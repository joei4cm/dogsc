"""Executable stand-in for Soft Silver spec prose.

Tokens, motion numbers, layout clamps, and capture availability used to live
only in markdown. These checks fail when a host drifts from the contract.
"""

from __future__ import annotations

from pathlib import Path
import re
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dogsc.errors import DogSCError
from dogsc.recorder import Recorder
from dogsc.sources import parse_idevice_list, wired_iphone_screen_availability

REPO = Path(__file__).resolve().parents[2]
LINUX = REPO / "linux"


def _css_root(text: str) -> str:
    match = re.search(r":root \{(?P<body>.*?)\n\}", text, re.S)
    if not match:
        raise AssertionError(":root block missing from app.css")
    return match.group("body")


def _css_var(root: str, name: str) -> str:
    match = re.search(rf"--{re.escape(name)}:\s*([^;]+);", root)
    if not match:
        raise AssertionError(f"--{name} missing from :root")
    return match.group(1).strip()


def _rel_luminance(hex_color: str) -> float:
    value = hex_color.lstrip("#")
    channels = [int(value[index : index + 2], 16) / 255 for index in (0, 2, 4)]

    def pivot(channel: float) -> float:
        if channel <= 0.04045:
            return channel / 12.92
        return ((channel + 0.055) / 1.055) ** 2.4

    red, green, blue = (pivot(channel) for channel in channels)
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def _contrast(foreground: str, background: str) -> float:
    lighter = max(_rel_luminance(foreground), _rel_luminance(background))
    darker = min(_rel_luminance(foreground), _rel_luminance(background))
    return (lighter + 0.05) / (darker + 0.05)


def _scrub_epsilon(source: str) -> tuple[float, float]:
    match = re.search(
        r"function scrubEpsilon\(exact, quality\) \{\n"
        r"    if \(exact\) return 0;\n"
        r'    return quality === "fast" \? ([0-9.]+) : ([0-9.]+);\n'
        r"  \}",
        source,
    )
    if not match:
        raise AssertionError("scrubEpsilon no longer matches the locked shape")
    return float(match.group(1)), float(match.group(2))


class TokenContractTests(unittest.TestCase):
    def setUp(self):
        self.css = (LINUX / "dogsc/web/app.css").read_text()
        self.root = _css_root(self.css)

    def test_soft_silver_tokens_and_contrast(self):
        expected = {
            "bg": "#ecedef",
            "panel": "#fdfdfe",
            "chrome": "#fdfdfe",
            "ink": "#1a1a1a",
            "muted": "#4a4a4a",
            "faint": "#5c5c5c",
            "platinum": "#1f1f1f",
            "red": "#ff453b",
        }
        for name, value in expected.items():
            self.assertEqual(_css_var(self.root, name), value)
        for name in ("compact", "control", "group", "card", "tile", "island", "float"):
            self.assertIn(f"--radius-{name}:", self.root)
        panel = _css_var(self.root, "panel")
        stage = _css_var(self.root, "bg")
        for name in ("ink", "muted", "faint"):
            color = _css_var(self.root, name)
            self.assertGreaterEqual(_contrast(color, panel), 4.5, name)
            self.assertGreaterEqual(_contrast(color, stage), 4.5, name)
        self.assertNotIn("purple", self.root.lower())
        self.assertNotIn("violet", self.root.lower())

    def test_focus_ring_is_neutral_not_browser_blue(self):
        self.assertIn(":focus { outline: none; }", self.css)
        match = re.search(
            r":focus-visible \{\n  outline: 2px solid rgba\((\d+), (\d+), (\d+), ([0-9.]+)\);",
            self.css,
        )
        self.assertIsNotNone(match)
        red, green, blue = (int(match.group(index)) for index in (1, 2, 3))
        self.assertEqual(red, green)
        self.assertEqual(green, blue)
        self.assertLess(red, 80)

    def test_segmented_and_rail_thumbs_exist(self):
        self.assertIn(".segmented .seg-thumb", self.css)
        self.assertIn(".inspector-rail .rail-thumb", self.css)

    def test_press_scale_tokens(self):
        self.assertIn("transform: scale(0.96)", self.css)
        self.assertIn("transform: scale(0.92)", self.css)

    def test_stage_dots_match_workspace_grid(self):
        block = re.search(r"\.stage-dots \{(?P<body>.*?)\n\}", self.css, re.S)
        self.assertIsNotNone(block)
        body = block.group("body")
        self.assertIn("rgba(0,0,0,0.11)", body)
        self.assertIn("0.6px", body)
        self.assertIn("24px 24px", body)

    def test_island_shadow_layers(self):
        self.assertIn("--contact-shadow:", self.root)
        self.assertIn("--soft-shadow:", self.root)
        self.assertIn("--ambient-shadow:", self.root)
        self.assertIn("1.5px", _css_var(self.root, "contact-shadow"))
        self.assertIn("18px", _css_var(self.root, "soft-shadow"))
        self.assertIn("44px", _css_var(self.root, "ambient-shadow"))


class LayoutContractTests(unittest.TestCase):
    def test_web_inspector_and_timeline_clamps(self):
        script = (LINUX / "dogsc/web/app.js").read_text()
        self.assertIn('localStorage.getItem("dogsc-inspector-w") || 384', script)
        self.assertIn("Math.min(Math.max(state.inspectorWidth || 360, 340), 480)", script)
        self.assertIn("Math.min(Math.max(state.timelineHeight || 248, 180), 420)", script)

    def test_qt6_inspector_clamp(self):
        qml = (LINUX / "native/qt6/main.qml").read_text()
        self.assertIn("property real inspectorWidth: 384", qml)
        self.assertIn("Math.min(480, Math.max(340, startW + delta))", qml)


class HostTokenTests(unittest.TestCase):
    def test_qt6_and_mygo_share_web_tokens(self):
        main = (LINUX / "native/qt6/main.qml").read_text()
        island = (LINUX / "native/qt6/RecorderIsland.qml").read_text()
        theme = (LINUX / "native/mygo/theme.go").read_text()
        for text in (main, island):
            self.assertIn('readonly property real settleMs: 380', text)
            self.assertIn('readonly property real morphMs: 500', text)
        self.assertIn('color: "#ecedef"', main)
        self.assertIn('readonly property color platinum: "#1f1f1f"', main)
        self.assertIn('readonly property color panel: "#fdfdfe"', main)
        self.assertIn('ui.Hex("#ecedef")', theme)
        self.assertIn('ui.Hex("#fdfdfe")', theme)
        self.assertIn('ui.Hex("#1f1f1f")', theme)
        self.assertIn("Duration: 500 * time.Millisecond", theme)
        self.assertRegex(theme, r"Bounce:\s+0\.18")
        self.assertIn("Duration: 380 * time.Millisecond", theme)
        self.assertRegex(theme, r"Bounce:\s+0,")

    def test_continuous_corner_smoothness(self):
        header = (LINUX / "native/qt6/ContinuousCorner.h").read_text()
        go = (LINUX / "native/mygo/continuous.go").read_text()
        qml = (LINUX / "native/qt6/ContinuousSdfPanel.qml").read_text()
        self.assertIn("qreal m_smoothness = 0.6;", header)
        self.assertIn("const continuousSmoothness float32 = 0.6", go)
        self.assertIn("property real smoothness: 0.6", qml)
        stage = (LINUX / "native/qt6/main.qml").read_text()
        self.assertIn('ctx.fillStyle = "rgba(0,0,0,0.11)"', stage)
        self.assertIn("x += 24", stage)
        self.assertIn("ctx.arc(x, y, 0.6,", stage)

    def test_sidecar_port_is_shared(self):
        cli = (LINUX / "dogsc/cli.py").read_text()
        server = (LINUX / "dogsc/server.py").read_text()
        bridge = (LINUX / "native/qt6/HostBridge.h").read_text()
        sidecar = (LINUX / "native/mygo/sidecar.go").read_text()
        self.assertIn("default=47321", cli)
        self.assertIn("port: int = 47321", server)
        self.assertIn("http://127.0.0.1:47321", bridge)
        self.assertIn('defaultSidecar = "http://127.0.0.1:47321"', sidecar)

    def test_mygo_does_not_keep_elements_or_glass(self):
        for path in (LINUX / "native/mygo").glob("*.go"):
            code = "\n".join(
                line for line in path.read_text().splitlines() if not line.strip().startswith("//")
            )
            self.assertNotIn("ui.Element", code, path.name)
            self.assertNotIn("plugins/glass", code, path.name)

    def test_qt6_package_list_lives_in_the_build_script(self):
        script = (LINUX / "native/qt6/smoke_build.sh").read_text()
        for package in (
            "qt6-base-dev",
            "qt6-declarative-dev",
            "qt6-shader-baker",
            "qt6-shadertools-dev",
            "libstdc++-14-dev",
            "libwayland-dev",
            "qml6-module-qtquick",
            "qml6-module-qtquick-controls",
            "qml6-module-qtquick-templates",
            "qml6-module-qtquick-layouts",
            "qml6-module-qtquick-window",
            "qml6-module-qtqml",
            "qml6-module-qtqml-workerscript",
            "qml6-module-qtqml-models",
        ):
            self.assertIn(package, script)
        go_mod = (LINUX / "native/mygo/go.mod").read_text()
        self.assertIn("go 1.27.3", go_mod)


class CaptureContractTests(unittest.TestCase):
    def test_wired_iphone_screen_is_unavailable(self):
        availability = wired_iphone_screen_availability()
        self.assertEqual(availability.id, "wired_iphone_screen")
        self.assertFalse(availability.available)
        self.assertEqual(availability.reason, "requires_macos_continuity_camera")
        phones = parse_idevice_list("00008030-001A1D123456789A\n")
        self.assertFalse(phones[0]["ready"])
        self.assertEqual(phones[0]["hint"], "linux-ios-continuity")

    def test_recorder_refuses_ios_without_a_capture_process(self):
        recorder = Recorder()
        with patch("dogsc.recorder.list_phones", return_value=[]), patch(
            "dogsc.recorder.subprocess.run"
        ) as spawned:
            with self.assertRaises(DogSCError) as caught:
                recorder._phone_command(
                    {"phone_id": "00008030-001A1D123456789A", "phone_platform": "ios"},
                    object(),
                    30,
                    [],
                    Path("/tmp/dogsc-ios-should-not-write.mp4"),
                )
        self.assertIn("Continuity", str(caught.exception))
        spawned.assert_not_called()


class PreviewContractTests(unittest.TestCase):
    def test_scrub_epsilon_matches_full_and_fast_contract(self):
        fast, full = _scrub_epsilon((LINUX / "dogsc/web/preview.js").read_text())
        self.assertEqual(fast, 0.08)
        self.assertEqual(full, 0.02)


if __name__ == "__main__":
    unittest.main()
