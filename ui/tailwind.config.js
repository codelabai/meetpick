/** meetpick Tailwind 설정 — Streamlit 위에 얹으므로 preflight(전역 리셋)는 끄고, ui/*.py 의 클래스만 생성한다.
 *  빌드: npm run build:css  →  ui/tailwind.css (커밋 대상)
 *  주의: 클래스 이름은 파이썬 문자열에 '완전한 형태'로 써야 스캔된다(f"bg-{tone}" 같은 조합 금지 — mp_kit.TONE 같은 맵을 쓸 것). */
module.exports = {
  content: ["./ui/**/*.py"],
  corePlugins: { preflight: false, container: false },
  theme: {
    extend: {
      colors: {
        bp: { DEFAULT: "#0e2a47", 2: "#133a61", 3: "#1f4a73", deep: "#0a1f36" },   // 청사진 남색
        ink: "#12263b",
        sub: "#5a6f84",
        muted: "#8a9bad",
        line: "#dfe7ef",
        paper: "#f5f8fb",
        grid: "#e6eef5",
        cyan: { DEFAULT: "#2c8fc9", soft: "#e4f2fb", light: "#9fd3f1" },
        safety: { DEFAULT: "#f26b1d", dark: "#d4560f", soft: "#fff0e6", light: "#ffb07a" }, // 안전 주황(개정 표시)
        hazard: { DEFAULT: "#ffc72c", soft: "#fff6d6" },                                     // 안전 테이프 노랑
        leaf: { DEFAULT: "#1f9d6b", soft: "#e3f6ee" },
        amber: { DEFAULT: "#b7800f", soft: "#fdf3dc" },
        rose: { DEFAULT: "#d64545", soft: "#fdeaea" },
        violet: { DEFAULT: "#8a5cd1", soft: "#f1ebfb" },
      },
      fontFamily: {
        sans: ['"Pretendard Variable"', "Pretendard", "-apple-system", "system-ui", "sans-serif"],
        display: ['"Gmarket Sans"', '"Pretendard Variable"', "sans-serif"],
        label: ['"Oswald"', '"Pretendard Variable"', "sans-serif"],
        mono: ['"IBM Plex Mono"', '"Pretendard Variable"', "Pretendard", "ui-monospace", "monospace"],
      },
      boxShadow: {
        soft: "0 2px 14px rgba(14,42,71,.07)",
        lift: "0 22px 50px -18px rgba(14,42,71,.38)",
      },
      maxWidth: { site: "1240px" },
    },
  },
};
