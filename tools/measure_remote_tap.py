# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Measure when a browser tap's expected pixels appear on a remote display."""

import argparse
import getpass
import math
import os
from pathlib import Path
import statistics
from urllib.parse import urlsplit

from playwright.sync_api import TimeoutError as PlaywrightTimeout
from playwright.sync_api import sync_playwright


WATCH_PAINT = """
window.tapMeasure = { paints: 0, started: null, result: null };
const measure = window.tapMeasure;
window.addEventListener("pointerdown", () => {
    if (measure.probes) measure.started = performance.now();
}, true);
window.addEventListener("pointerup", () => {
    if (measure.started !== null) measure.held = performance.now() - measure.started;
}, true);
const put = CanvasRenderingContext2D.prototype.putImageData;
CanvasRenderingContext2D.prototype.putImageData = function (image, ...args) {
    put.call(this, image, ...args);
    if (this.canvas.id !== "c") return;
    measure.paints++;
    if (measure.started === null || measure.result !== null) return;
    const matching = measure.probes.every(([x, y, r, g, b]) => {
        const i = (y * image.width + x) * 4;
        return image.data[i] === r && image.data[i+1] === g && image.data[i+2] === b;
    });
    if (matching) measure.result = performance.now() - measure.started;
};
"""


def point(value: str) -> list[int]:
    coordinates = [int(part) for part in value.split(",")]
    if len(coordinates) != 2 or min(coordinates) < 0:
        raise argparse.ArgumentTypeError("use X,Y with nonnegative coordinates")
    return coordinates


def pixel(value: str) -> list[int]:
    coordinates, color = value.rsplit(",", 1)
    rgb = bytes.fromhex(color)
    if len(rgb) != 3:
        raise argparse.ArgumentTypeError("use an RRGGBB color")
    return [*point(coordinates), *rgb]


def click(page, target: list[int]) -> None:
    x, y = page.locator("#c").evaluate(
        """(c, [x, y]) => {
            const r = c.getBoundingClientRect();
            return [r.left + (x + 0.5) * r.width / c.width,
                    r.top + (y + 0.5) * r.height / c.height];
        }""",
        target,
    )
    page.mouse.click(x, y, delay=0)


def wait_for_pixels(page, probes: list[list[int]], timeout: int) -> None:
    page.wait_for_function(
        """(probes) => {
            const g = document.getElementById("c").getContext("2d");
            return probes.every(([x, y, r, green, b]) => {
                const p = g.getImageData(x, y, 1, 1).data;
                return p[0] === r && p[1] === green && p[2] === b;
            });
        }""",
        arg=probes,
        polling=100,
        timeout=timeout,
    )


def password(url: str, webrepl_password: bool) -> str:
    if webrepl_password:
        from mcuctl.boards import get_password

        host = urlsplit(url).hostname
        value = get_password(f"ws://{host}:8266")
        if value:
            return value
    return os.environ.get("REMOTE_DISPLAY_PASSWORD") or getpass.getpass("Display password: ")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url", help="the display page, including /display/")
    parser.add_argument("--tap", type=point, help="title-bar icon as X,Y")
    parser.add_argument("--dismiss", type=point, help="dismiss the picker at X,Y")
    parser.add_argument("--opened", type=pixel, action="append", help="picker pixel as X,Y,RRGGBB")
    parser.add_argument("--closed", type=pixel, action="append", help="Home pixel as X,Y,RRGGBB")
    parser.add_argument("--count", type=int, default=20)
    parser.add_argument("--warmup", type=int, default=1, help="unmeasured taps before the run")
    parser.add_argument("--timeout-ms", type=int, default=6000)
    parser.add_argument("--inspect", type=Path, help="capture the canvas to this PNG instead of timing")
    parser.add_argument("--webrepl-password", action="store_true", help="use the password saved by mcuctl")
    args = parser.parse_args()
    if args.warmup < 0 or args.timeout_ms <= 0:
        parser.error("use a nonnegative --warmup and a positive --timeout-ms")
    if not args.inspect and not all((args.tap, args.dismiss, args.opened, args.closed, args.count > 0)):
        parser.error("timing requires --tap, --dismiss, --opened, --closed and a positive --count")
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 1024, "height": 768})
        page.set_default_timeout(args.timeout_ms)
        page.add_init_script(WATCH_PAINT)
        page.goto(args.url, timeout=20000)
        page.wait_for_function(
            'document.querySelector("#f").style.display === "block" || tapMeasure.paints > 0',
            timeout=20000,
        )
        if page.locator("#f").is_visible():
            page.locator("#p").fill(password(args.url, args.webrepl_password))
            page.locator("#p").press("Enter")
        page.wait_for_function("tapMeasure.paints > 0", timeout=20000)
        if args.inspect:
            page.wait_for_timeout(1200)
            if args.tap:
                click(page, args.tap)
                page.wait_for_timeout(args.timeout_ms)
            page.locator("#c").screenshot(path=args.inspect)
            return

        page.wait_for_timeout(700)
        for _ in range(args.warmup):
            wait_for_pixels(page, args.closed, 20000)
            click(page, args.tap)
            wait_for_pixels(page, args.opened, 20000)
            page.wait_for_timeout(350)
            click(page, args.dismiss)
            wait_for_pixels(page, args.closed, 20000)
            page.wait_for_timeout(500)

        samples = []
        for trial in range(1, args.count + 1):
            wait_for_pixels(page, args.closed, args.timeout_ms)
            page.evaluate(
                "(probes) => Object.assign(tapMeasure, {probes, started: null, result: null, held: null})",
                args.opened,
            )
            click(page, args.tap)
            try:
                page.wait_for_function("tapMeasure.result !== null", timeout=args.timeout_ms)
            except PlaywrightTimeout:
                print(f"{trial:02d} missed after {args.timeout_ms} ms", flush=True)
                try:
                    page.wait_for_function("tapMeasure.result !== null", timeout=args.timeout_ms)
                except PlaywrightTimeout:
                    continue
            else:
                delay, held = page.evaluate("[tapMeasure.result, tapMeasure.held]")
                samples.append(delay)
                print(f"{trial:02d} {delay:.1f} ms (held {held:.1f} ms)", flush=True)
            page.evaluate("tapMeasure.probes = null")
            page.wait_for_timeout(350)
            click(page, args.dismiss)
            wait_for_pixels(page, args.closed, args.timeout_ms)
            page.wait_for_timeout(300)

        missed = args.count - len(samples)
        print(f"{missed}/{args.count} missed ({missed / args.count:.1%})")
        if samples:
            samples.sort()
            print(
                f"min {samples[0]:.1f} ms, median {statistics.median(samples):.1f} ms, "
                f"p90 {samples[math.ceil(len(samples) * 0.9) - 1]:.1f} ms, max {samples[-1]:.1f} ms"
            )


if __name__ == "__main__":
    main()
