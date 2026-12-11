"""Day028·029·039~043: 골든셋 25문항 전체 통과, Ragas 품질 게이트, 유출 0건, 번복 오답 0, 청킹·메타 필터 비교"""
from eval.run_eval import cohen_kappa, run


def test_golden_gate_and_leakage():
    rep = run(write=False)
    s, c = rep["summary"], rep["compare"]
    assert s["golden_problems"] == [] and s["passed"] == s["golden_size"] == 25
    assert s["quality_gate"]["all_pass"] and s["refusal_accuracy"] == 1.0
    assert s["leak_count"] == 0 and s["pii_in_index"] == 0 and s["stale_ok"] == "4/4"
    assert rep["calibration"]["judge_kappa"] >= 0.6 and rep["eval_leakage"] == []
    # 결정 이력 경로는 번복된 안건에서 옛 결정을 답하지 않는다(검색만 쓰면 틀리는 질문이 있다)
    assert c["lineage"]["lineage_wrong_rate"] == 0.0 < c["lineage"]["search_only_wrong_rate"]
    # 자기질의 메타 필터가 기간·회의·발언자 조건 질문의 1위를 바로잡는다
    assert c["metafilter"]["자기질의 메타 필터"]["hit@1"] > c["metafilter"]["필터 없음 · 머리말 없음"]["hit@1"]
    ch = c["chunking"]
    assert ch["agenda"]["hit@1"] >= max(v["hit@1"] for v in ch.values()) and ch["agenda"]["stale@1"] == 0.0


def test_kappa():
    assert cohen_kappa([1, 1, 0, 0], [1, 1, 0, 0]) == 1.0
    assert cohen_kappa([1, 0, 1, 0], [0, 1, 0, 1]) == -1.0
