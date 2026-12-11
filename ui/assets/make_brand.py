"""meetpick 브랜드 자산 생성기 — 심볼(SVG)과 파비콘·봇 아바타(PNG)를 같은 좌표로 만든다.

심볼: 청사진(남색 바탕 + 하늘색 모눈) 위의 흰 말풍선(=회의에서 오간 말) 안에 결정 표시(체크),
오른쪽 위 주황 삼각형은 도면의 개정 표시(REV Δ) — 결정이 바뀐 이력을 추적한다는 뜻.
실행: python ui/assets/make_brand.py
"""
from pathlib import Path

from PIL import Image, ImageDraw

OUT = Path(__file__).parent
NAVY, GRID, WHITE, ORANGE, PAPER = "#0e2a47", "#2c5a86", "#ffffff", "#f26b1d", "#eef4f9"

SVG = f"""<svg xmlns="http://www.w3.org/2000/svg" width="64" height="64" viewBox="0 0 64 64">
  <rect x="2" y="2" width="60" height="60" rx="14" fill="{NAVY}"/>
  <path d="M2 22h60M2 42h60M22 2v60M42 2v60" stroke="{GRID}" stroke-width="1.2"/>
  <path d="M15 16h30a7 7 0 0 1 7 7v15a7 7 0 0 1-7 7H28l-9 7 1.6-7H15a7 7 0 0 1-7-7V23a7 7 0 0 1 7-7z" fill="{WHITE}"/>
  <path d="M19 31l6 6 12-12" fill="none" stroke="{NAVY}" stroke-width="4.4" stroke-linecap="round" stroke-linejoin="round"/>
  <path d="M51 4l10 17H41z" fill="{ORANGE}" stroke="{NAVY}" stroke-width="2" stroke-linejoin="round"/>
</svg>
"""


def draw_mark(size: int, bg: str | None = None, pad: float = 0.0) -> Image.Image:
    S = 8
    W = size * S
    img = Image.new("RGBA", (W, W), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    if bg:
        d.ellipse([0, 0, W - 1, W - 1], fill=bg)
    k = W * (1 - 2 * pad) / 64
    o = W * pad

    def T(x, y):
        return (o + x * k, o + y * k)

    def R(x0, y0, x1, y1):
        return [*T(x0, y0), *T(x1, y1)]

    d.rounded_rectangle(R(2, 2, 62, 62), radius=14 * k, fill=NAVY)
    for v in (22, 42):
        d.line([T(4, v), T(60, v)], fill=GRID, width=max(1, int(1.2 * k)))
        d.line([T(v, 4), T(v, 60)], fill=GRID, width=max(1, int(1.2 * k)))
    d.rounded_rectangle(R(8, 16, 52, 45), radius=7 * k, fill=WHITE)
    d.polygon([T(22, 44), T(19, 52), T(30, 44)], fill=WHITE)
    d.line([T(19, 31), T(25, 37), T(37, 25)], fill=NAVY, width=int(4.4 * k), joint="curve")
    d.polygon([T(51, 4), T(61, 21), T(41, 21)], fill=ORANGE, outline=NAVY, width=int(2 * k))
    return img.resize((size, size), Image.LANCZOS)


if __name__ == "__main__":
    (OUT / "mark.svg").write_text(SVG, encoding="utf-8")
    draw_mark(64).save(OUT / "favicon.png")
    draw_mark(32).save(OUT / "favicon-32.png")
    draw_mark(180, bg=PAPER, pad=0.12).save(OUT / "apple-touch-icon.png")
    draw_mark(128, bg=PAPER, pad=0.14).save(OUT / "avatar_bot.png")
    print("ok")
