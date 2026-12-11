"""페르소나 아바타 생성기 — 플랫 일러스트 초상 + 현장 안전모.

안전모 색이 소속을 말한다(현장 관행): 흰색 = 원청 관리자, 주황 = 협력업체, 파랑 = 발주처 감독.
실행: python ui/assets/make_avatars.py → avatar_kim/lee/hong/park.png (128px)
"""
from pathlib import Path

from PIL import Image, ImageDraw

OUT = Path(__file__).parent
S = 4  # 슈퍼샘플링 배율
PX = 128

SKIN, SKIN_SHADE, LINE = "#f3c9a2", "#e8b58d", "#3a2e28"


def base(bg):
    img = Image.new("RGBA", (PX * S, PX * S), bg)
    return img, ImageDraw.Draw(img)


def T(v):
    return int(round(v * S))


def person(d, skin, shirt, hair_back, fringe, extras=(), glasses=False):
    # 어깨(셔츠)
    d.ellipse([T(22), T(96), T(106), T(190)], fill=shirt)
    # 목
    d.rectangle([T(56), T(82), T(72), T(102)], fill=SKIN_SHADE)
    # 뒷머리
    d.ellipse([T(33), T(25), T(95), T(97)], fill=hair_back)
    # 얼굴
    d.ellipse([T(39), T(37), T(89), T(91)], fill=skin)
    # 귀
    d.ellipse([T(35), T(58), T(43), T(70)], fill=skin)
    d.ellipse([T(85), T(58), T(93), T(70)], fill=skin)
    # 앞머리·스타일
    fringe(d)
    # 눈썹
    d.arc([T(49), T(56), T(61), T(62)], 200, 340, fill=LINE, width=T(1.6))
    d.arc([T(67), T(56), T(79), T(62)], 200, 340, fill=LINE, width=T(1.6))
    # 눈
    d.ellipse([T(51), T(61), T(57), T(68)], fill=LINE)
    d.ellipse([T(71), T(61), T(77), T(68)], fill=LINE)
    # 입 (미소)
    d.arc([T(56), T(72), T(72), T(84)], 20, 160, fill="#b06a4f", width=T(2.2))
    for fn in extras:
        fn(d)
    if glasses:
        for x0 in (45, 67):
            d.rounded_rectangle([T(x0), T(58), T(x0 + 16), T(72)], radius=T(4), outline=LINE, width=T(2))
        d.line([T(61), T(63), T(67), T(63)], fill=LINE, width=T(2))


def bob(d):
    # 김모란: 단발 — 이마를 덮는 앞머리 + 양옆을 감싸는 머리
    d.pieslice([T(37), T(30), T(91), T(80)], 180, 360, fill="#4a3527")
    d.rectangle([T(37), T(52), T(47), T(84)], fill="#4a3527")
    d.rectangle([T(81), T(52), T(91), T(84)], fill="#4a3527")
    d.polygon([(T(40), T(54)), (T(88), T(54)), (T(88), T(44)), (T(64), T(56)), (T(40), T(44))], fill="#4a3527")


def tied(d):
    # 이오리: 뒤로 묶은 머리 — 높은 이마 + 뒤쪽 묶음
    d.ellipse([T(76), T(22), T(92), T(38)], fill="#221d1a")
    d.pieslice([T(39), T(28), T(89), T(72)], 180, 360, fill="#221d1a")
    d.rectangle([T(39), T(48), T(44), T(64)], fill="#221d1a")
    d.rectangle([T(84), T(48), T(89), T(64)], fill="#221d1a")


def longhair(d):
    # 박미금: 어깨까지 오는 긴 머리
    d.rectangle([T(31), T(50), T(43), T(106)], fill="#5b4232")
    d.rectangle([T(85), T(50), T(97), T(106)], fill="#5b4232")
    d.pieslice([T(35), T(26), T(93), T(78)], 180, 360, fill="#5b4232")
    d.polygon([(T(38), T(52)), (T(90), T(52)), (T(90), T(40)), (T(64), T(50)), (T(38), T(40))], fill="#5b4232")


def short(d):
    # 홍기흥: 짧게 넘긴 머리 + 넥타이(팀장)
    d.pieslice([T(38), T(30), T(90), T(72)], 180, 360, fill="#2a2420")
    d.polygon([(T(40), T(50)), (T(88), T(50)), (T(88), T(44)), (T(70), T(40)), (T(52), T(46)), (T(40), T(44))], fill="#2a2420")
    d.polygon([(T(60), T(100)), (T(68), T(100)), (T(66), T(124)), (T(64), T(128)), (T(62), T(124))], fill="#f2c94c")


def helmet(color, stripe):
    def draw(d):
        d.pieslice([T(33), T(22), T(95), T(82)], 180, 360, fill=color)             # 모자 몸통
        d.rounded_rectangle([T(27), T(49), T(101), T(57)], radius=T(4), fill=color)  # 챙
        d.rectangle([T(60), T(23), T(68), T(52)], fill=stripe)                      # 가운데 띠
        d.arc([T(33), T(22), T(95), T(82)], 180, 360, fill="#00000033", width=T(1.4))
    return draw


def make(name, bg, shirt, hair_back, fringe, glasses=False, hat=None):
    img, d = base(bg)
    person(d, SKIN, shirt, hair_back, fringe, extras=(hat,) if hat else (), glasses=glasses)
    img.resize((PX, PX), Image.LANCZOS).save(OUT / f"avatar_{name}.png")


if __name__ == "__main__":
    make("hong", "#e3edf6", "#0e2a47", "#2a2420", short, hat=helmet("#ffffff", "#d7e3ee"))          # 홍기흥 원청 현장소장
    make("kim", "#e8f3fb", "#2c5a86", "#4a3527", bob, hat=helmet("#ffffff", "#d7e3ee"))            # 김모란 원청 공무
    make("lee", "#fff0e6", "#5b6b7a", "#221d1a", tied, hat=helmet("#f26b1d", "#ffb07a"))           # 이오리 협력업체
    make("park", "#e6f0ff", "#1f6fb2", "#5b4232", longhair, glasses=True, hat=helmet("#2f7fd0", "#8cbcf0"))  # 박미금 발주처
    print("ok")
