#!/usr/bin/env python3
"""Local mock of the study backend used by the study-epaper-75 firmware.

It implements exactly the contract described in docs/study-device-design_zh.md,
so the device can be exercised before the real backend exists:

    GET /api/eink/queue?limit=20
    GET /api/eink/page?id=<id>&mode=question|answer
    GET /api/eink/preview?id=<id>&mode=question|answer   (PNG, needs Pillow)
    GET /api/study/audio?id=<id>&subject=<subject>       (404 unless --audio-dir)

Page bodies are 800x480 monochrome bitmaps: 48000 bytes, row major, 100 bytes
per row, MSB first, 0 = black, 1 = white.

Usage:
    python scripts/study_backend_mock.py --port 3000
    curl -s "http://127.0.0.1:3000/api/eink/page?id=1&mode=question" | wc -c

Pillow is optional. Without it the pages are geometric test patterns instead of
text, which is still enough to verify framing, polarity and refresh behaviour.
"""

import argparse
import hashlib
import io
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

PANEL_W = 800
PANEL_H = 480
PAGE_BYTES = PANEL_W // 8 * PANEL_H  # 48000

SUBJECTS = ("math", "chinese", "english")
TITLES = ("圆的性质", "生字：春天", "单词：apple", "分数加减", "词语：认真", "单词：world")


def _load_font(size):
    """Return a PIL font for CJK text, or None when Pillow/fonts are missing."""
    try:
        from PIL import ImageFont
    except Exception:
        return None
    candidates = [
        r"C:\Windows\Fonts\msyhbd.ttc",
        r"C:\Windows\Fonts\msyh.ttc",
        r"C:\Windows\Fonts\simhei.ttf",
        "/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc",
        "/System/Library/Fonts/PingFang.ttc",
    ]
    for path in candidates:
        try:
            return ImageFont.truetype(path, size)
        except Exception:
            continue
    return None


def _wrap(text, font, draw, max_width):
    lines, current = [], ""
    for ch in text:
        probe = current + ch
        if draw.textlength(probe, font=font) <= max_width or not current:
            current = probe
        else:
            lines.append(current)
            current = ch
    if current:
        lines.append(current)
    return lines


def render_with_pillow(item_id, index, mode, total):
    from PIL import Image, ImageDraw

    image = Image.new("L", (PANEL_W, PANEL_H), 255)
    draw = ImageDraw.Draw(image)

    title_font = _load_font(30)
    body_font = _load_font(28)
    small_font = _load_font(20)

    subject = SUBJECTS[index % len(SUBJECTS)]
    title = TITLES[index % len(TITLES)]

    # Header
    draw.rectangle([0, 0, PANEL_W, 64], fill=0)
    draw.text((24, 14), f"{index + 1}/{total}", font=title_font, fill=255)
    draw.text((PANEL_W - 24 - 240, 18), f"{subject}  {title}", font=small_font, fill=255)

    if body_font is not None:
        if mode == "answer":
            lines = ["学生答案：B", "正确答案：C", "", f"知识点：{title}", "",
                     "错因：单位换算时把厘米当成了米。"]
        else:
            lines = [f"第 {index + 1} 题（{subject}）", "",
                     "小明从家到学校要走 1.2 千米，他已经走了 480 米，",
                     "剩下的路占全程的几分之几？", "",
                     "A. 3/5    B. 2/5    C. 1/2    D. 3/4"]
        y = 92
        for line in lines:
            for wrapped in _wrap(line, body_font, draw, PANEL_W - 48) if line else [""]:
                draw.text((24, y), wrapped, font=body_font, fill=0)
                y += 44

    # Footer
    draw.line([(0, 436), (PANEL_W, 436)], fill=0, width=2)
    if small_font is not None:
        draw.text((24, 444), "KEY  prev / next / answer", font=small_font, fill=0)

    return image.convert("1")


def render_page(item_id, index, mode, total):
    image = render_with_pillow(item_id, index, mode, total)
    data = image.tobytes()
    if len(data) != PAGE_BYTES:
        raise RuntimeError(f"rendered {len(data)} bytes, expected {PAGE_BYTES}")
    return data


def render_pattern_bytes(index, mode):
    """Pure-python page used when Pillow is unavailable."""
    frame = bytearray(b"\xff" * PAGE_BYTES)

    def set_pixel(x, y, black):
        if 0 <= x < PANEL_W and 0 <= y < PANEL_H:
            offset = y * (PANEL_W // 8) + (x >> 3)
            mask = 0x80 >> (x & 7)
            if black:
                frame[offset] &= ~mask & 0xFF
            else:
                frame[offset] |= mask

    # Border
    for x in range(PANEL_W):
        for t in range(3):
            set_pixel(x, t, True)
            set_pixel(x, PANEL_H - 1 - t, True)
    for y in range(PANEL_H):
        for t in range(3):
            set_pixel(t, y, True)
            set_pixel(PANEL_W - 1 - t, y, True)

    # Checker board whose cell size depends on the item, so pages differ.
    cell = 16 + (index % 4) * 8
    top = 96
    bottom = 360
    for y in range(top, bottom):
        cy = (y - top) // cell
        for x in range(64, PANEL_W - 64):
            if ((x // cell) + cy) % 2 == 0:
                set_pixel(x, y, True)

    # Answer pages get an inverted band so the flip is obvious.
    if mode == "answer":
        for y in range(top, top + 60):
            for x in range(64, PANEL_W - 64):
                offset = y * (PANEL_W // 8) + (x >> 3)
                frame[offset] ^= 0xFF

    return bytes(frame)


class StudyMockHandler(BaseHTTPRequestHandler):
    items = 6

    def log_message(self, fmt, *args):  # quieter default logging
        print(f"[mock] {self.address_string()} {fmt % args}")

    def _etag(self, item_id, mode):
        digest = hashlib.md5(f"{item_id}:{mode}:v1".encode()).hexdigest()
        return digest[:16]

    def _send_page(self, item_id, mode, want_preview=False):
        index = (int(item_id) - 1) % self.items if item_id.isdigit() else 0
        mode = "answer" if mode == "answer" else "question"

        if want_preview:
            try:
                image = render_with_pillow(item_id, index, mode, self.items)
            except Exception as exc:  # Pillow missing
                self.send_error(503, f"preview needs Pillow: {exc}")
                return
            buffer = io.BytesIO()
            image.convert("L").save(buffer, format="PNG")
            body = buffer.getvalue()
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        try:
            body = render_page(item_id, index, mode, self.items)
        except Exception:
            body = render_pattern_bytes(index, mode)

        etag = self._etag(item_id, mode)
        if self.headers.get("If-None-Match") == etag:
            self.send_response(304)
            self.send_header("ETag", etag)
            self.end_headers()
            return

        self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("ETag", etag)
        self.send_header("Cache-Control", "max-age=600")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        parsed = urlparse(self.path)
        query = parse_qs(parsed.query)

        if parsed.path == "/api/eink/queue":
            limit = int(query.get("limit", ["20"])[0])
            count = min(limit, self.items)
            items = []
            for i in range(count):
                # Mirrors the live backend: numeric id, index, hasPhoto,
                # partCount and kp. No etag and no per-item URLs.
                items.append(
                    {
                        "id": i + 1,
                        "index": i + 1,
                        "hasPhoto": i % 3 == 2,
                        "partCount": 1,
                        "kp": TITLES[i % len(TITLES)],
                    }
                )
            body = json.dumps(
                {"count": count, "updatedAt": "2026-12-07T12:00:00+08:00", "items": items},
                ensure_ascii=False,
            ).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        if parsed.path == "/api/eink/page":
            self._send_page(query.get("id", ["1"])[0], query.get("mode", ["question"])[0])
            return

        if parsed.path == "/api/eink/preview":
            self._send_page(
                query.get("id", ["1"])[0], query.get("mode", ["question"])[0], want_preview=True
            )
            return

        if parsed.path == "/api/study/audio":
            self.send_error(404, "mock backend has no audio; pass --audio-dir to serve files")
            return

        self.send_error(404, "unknown endpoint")


def main():
    parser = argparse.ArgumentParser(description="Mock study backend for the e-paper firmware")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=3000)
    parser.add_argument("--items", type=int, default=6, help="queue length to serve")
    args = parser.parse_args()

    StudyMockHandler.items = args.items
    server = ThreadingHTTPServer((args.host, args.port), StudyMockHandler)
    print(f"[mock] study backend on http://{args.host}:{args.port}  ({args.items} items)")
    print(f"[mock] page size: {PAGE_BYTES} bytes")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[mock] stopped")


if __name__ == "__main__":
    main()
