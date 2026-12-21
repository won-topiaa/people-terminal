"""반도체 공포탐욕지수 매일 기록.

    python -m terminal.semi_daily            # data/semi/latest.json · history.csv 갱신

GitHub Actions(.github/workflows/semi-daily.yml)가 하루 두 번 돌리고 바뀐 값을 저장소에 올린다.
- latest.json : 화면 위젯과 같은 모양의 오늘 값 + 만든 시각
- history.csv : 날짜(국내 거래일)별 지수 · 미국 · 국내 · 묶음 점수. 매번 전체 기간을 다시 계산한다
                (같은 자료면 같은 값. 지난 값이 바뀌면 원자료가 고쳐진 것).
가격 원자료는 저장하지 않고 계산된 점수만 남긴다.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import sys
from pathlib import Path

from . import semi as M
from .sources import ROOT, now_kst

US_GROUPS = ["trend", "vol", "breadth", "flow"]
KR_GROUPS = ["trend", "vol", "breadth", "flow", "cycle"]


def _iso(d: str) -> str:
    return f"{d[:4]}-{d[4:6]}-{d[6:8]}"


def history_rows(us: dict, kr: dict, total: list[tuple[str, float]]) -> list[dict]:
    """국내 거래일마다 한 줄. 미국 값은 그날까지 나온 가장 최근 미국 거래일 값."""
    us_total = M.align(kr["dates"], {d: v for d, v in zip(us["dates"], us["total"]) if v is not None})
    us_groups = {g: M.align(kr["dates"], {d: v for d, v in zip(us["dates"], us["groups"][g]) if v is not None})
                 for g in US_GROUPS if g in us["groups"]}
    idx = {d: v for d, v in total}
    rows = []
    for i, d in enumerate(kr["dates"]):
        if d not in idx:
            continue
        r = {"date": _iso(d), "index": round(idx[d], 1), "band": M.band(idx[d]),
             "us": round(us_total[i], 1), "kr": round(kr["total"][i], 1)}
        for g in US_GROUPS:
            v = us_groups.get(g, [None] * len(kr["dates"]))[i]
            r[f"us_{g}"] = "" if v is None else round(v, 1)
        for g in KR_GROUPS:
            v = kr["groups"].get(g, [None] * len(kr["dates"]))[i]
            r[f"kr_{g}"] = "" if v is None else round(v, 1)
        rows.append(r)
    return rows


TRY_AGAIN = 75  # EX_TEMPFAIL: 바깥 출처를 잠깐 못 받음(워크플로가 10분 뒤 다시)


def main() -> int:
    ap = argparse.ArgumentParser(description="반도체 공포탐욕지수 매일 기록")
    ap.add_argument("--out", default=str(ROOT / "data" / "semi"))
    ap.add_argument("--skip-without-cycle", action="store_true",
                    help="업황(ECOS 수출)을 못 받으면 기록하지 않는다. 다른 산식의 숫자가 섞이지 않게(GitHub Actions용)")
    a = ap.parse_args()
    now = now_kst()
    built = M.build(now.date())
    latest = M.semis(now.date(), built)
    if not any(g["key"] == "cycle" for m in latest["markets"] for g in m["groups"]):
        if a.skip_without_cycle:
            if os.environ.get("ECOS_KEY"):  # 키는 있는데 못 받음 = 잠깐 막힘: 75(다시 해 볼 만함)로 끝내 워크플로가 10분 뒤 다시
                print("::warning::업황(반도체 수출)을 못 받았습니다. 10분 뒤 다시 받습니다.")
                return TRY_AGAIN
            print("::warning::업황(반도체 수출)을 못 받아 기록하지 않았습니다. Secret ECOS_KEY를 확인하세요.")
            return 0
        print("! 업황(반도체 수출) 없이 계산함 — ECOS_KEY 확인", file=sys.stderr)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "latest.json").write_text(json.dumps({**latest, "generated_at": now.isoformat(timespec="seconds")},
                                                ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    rows = history_rows(*built)
    with (out / "history.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    last = rows[-1]
    print(f"{last['date']} 반도체 공포탐욕지수 {last['index']} ({last['band']}) · 미국 {last['us']} · 국내 {last['kr']}"
          f" · 기록 {len(rows)}일 ({rows[0]['date']}~)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
