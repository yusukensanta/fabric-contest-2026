"""ローカル試算：空調の「停止欠落」検知と回避できた損失の金額化（Polars版）

Fabric Notebook（fabric/nb_02_detect）と同じロジックを、Fabric の外で
再現・検証するためのスクリプト。入力は Contoso Coffee ダミーデータ。

使い方:
    python local_trial.py --data /path/to/contoso-coffee-dummy-data/data

期待値（tests/expected_values.md）:
    運転区間 14,296本 / 16時間超は S10 の 588.75時間のみ
    超過 654 kWh / 30円換算 約19,600円

実装上の割り切り:
    集合演算（読み込み・as-of 結合・集計）は Polars の式で書く。
    開始／停止のペアリングだけは本質的に逐次的な状態機械なので、
    グループ単位でイベント列を走査する（対象は3.1万件と小さい）。
"""
import argparse
import glob
from datetime import date, time, timedelta

import polars as pl

UNIT_PRICE_JPY = 30  # 電力単価の仮置き（円/kWh）。前提として記事・READMEに明記する
LONG_RUN_HOURS = 16  # これを超える運転区間を「停止欠落」として検知する
GRACE_H = 1          # 営業時間の前後猶予
FULL_CLOSURE_TYPES = ["年始休業", "臨時休業", "改装休業"]  # 短縮営業は含めない（空調も短縮スケジュールに従うため）


def load(data_dir: str):
    hvac = pl.read_csv(
        f"{data_dir}/05_facility_energy/hvac_settings_log.csv",
        try_parse_dates=True,
    )
    energy = pl.concat(
        [pl.read_csv(f, try_parse_dates=True)
         for f in sorted(glob.glob(f"{data_dir}/05_facility_energy/energy_usage_30min/*.csv"))]
    )
    stores = pl.read_csv(f"{data_dir}/01_retail_ec/stores.csv")
    closures = pl.read_csv(f"{data_dir}/01_retail_ec/store_closures.csv", try_parse_dates=True)
    return hvac, energy, stores, closures


def reconstruct_intervals(hvac: pl.DataFrame) -> pl.DataFrame:
    """運転開始→運転停止をペアにして運転区間を復元する。

    停止が来ないまま次の開始が来た場合、区間は継続中として扱い、
    重複した開始は duplicate_starts として数える（＝停止欠落の指紋）。
    """
    rows = []
    events = hvac.sort(["site_id", "zone", "event_time"]).select(
        ["site_id", "zone", "event_time", "event_type"]
    )
    for (site, zone), g in events.group_by(["site_id", "zone"], maintain_order=True):
        open_time, dup, first_dup = None, 0, None
        for ev_time, ev_type in zip(g["event_time"], g["event_type"]):
            if ev_type == "運転開始":
                if open_time is None:
                    open_time, dup, first_dup = ev_time, 0, None
                else:
                    dup += 1
                    if first_dup is None:
                        first_dup = ev_time  # ルールBの検知可能時刻（翌朝バッチで確定）
            elif ev_type == "運転停止" and open_time is not None:
                rows.append({
                    "site_id": site, "zone": zone, "start": open_time, "stop": ev_time,
                    "hours": (ev_time - open_time).total_seconds() / 3600,
                    "duplicate_starts": dup, "first_duplicate_start": first_dup,
                })
                open_time, dup, first_dup = None, 0, None
        if open_time is not None:  # 閉じていない区間（データ期間末尾）
            rows.append({
                "site_id": site, "zone": zone, "start": open_time, "stop": None,
                "hours": None, "duplicate_starts": dup, "first_duplicate_start": first_dup,
            })
    return pl.DataFrame(
        rows, schema_overrides={"first_duplicate_start": pl.Datetime}
    ).sort("start")


def outside_hours(intervals: pl.DataFrame, stores: pl.DataFrame,
                  closures: pl.DataFrame) -> dict[str, float]:
    """店舗の営業時間（前後 GRACE_H 時間の猶予）の外に重なる運転時間を数える。"""
    hours = {r["store_id"]: (r["open_time"], r["close_time"]) for r in stores.iter_rows(named=True)}
    closed_days = set(
        (r["store_id"], r["date"])
        for r in closures.filter(pl.col("closure_type").is_in(FULL_CLOSURE_TYPES)).iter_rows(named=True)
    )
    result: dict[str, float] = {}
    for iv in intervals.filter(pl.col("stop").is_not_null()).iter_rows(named=True):
        site = iv["site_id"]
        if site not in hours:
            continue
        o_str, c_str = hours[site]
        oh, om = map(int, o_str.split(":"))
        ch, cm = map(int, c_str.split(":"))
        t, total = iv["start"], 0.0
        while t < iv["stop"]:
            nxt = min(iv["stop"], t.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1))
            seg = (nxt - t).total_seconds() / 3600
            day_open = t.replace(hour=oh, minute=om, second=0, microsecond=0) - timedelta(hours=GRACE_H)
            day_close = t.replace(hour=ch, minute=cm, second=0, microsecond=0) + timedelta(hours=GRACE_H)
            if (site, t.date()) in closed_days:
                total += seg  # 全日休業日は全時間帯が時間外
            else:
                inside = max(0.0, (min(nxt, day_close) - max(t, day_open)).total_seconds() / 3600)
                total += seg - inside
            t = nxt
        if total > 0:
            result[site] = result.get(site, 0.0) + total
    return result


def excess_kwh(energy: pl.DataFrame, intervals: pl.DataFrame,
               stores: pl.DataFrame, site: str) -> tuple[float, float]:
    """事故区間の「時間外コマ」の電力を、as-of 結合で付けた空調状態で切り出す。

    30分グリッドへ、その時刻に有効な運転区間を join_asof（後方参照）で結合し、
    営業時間（前後 GRACE_H 時間の猶予）の外にあり、かつ空調が運転中のコマを対象にする。
    ベースロードは同店の 2:00〜4:00 コマの中央値（事故期間を除く）。
    戻り値は (時間外コマ合計 kWh, 超過 kWh)。
    """
    incident = intervals.filter(pl.col("site_id") == site).sort("start")
    start, stop = incident["start"][0], incident["stop"][0]

    e = energy.filter(pl.col("site_id") == site).sort("timestamp")
    baseload = e.filter(
        pl.col("timestamp").dt.hour().is_in([2, 3])
        & ~pl.col("timestamp").is_between(start, stop)
    )["electricity_kwh"].median()

    state = e.join_asof(
        incident.select(
            pl.col("start").alias("timestamp"),
            pl.col("stop"),
            pl.lit(True).alias("hvac_running"),
        ),
        on="timestamp",
        strategy="backward",
    ).with_columns(
        (pl.col("hvac_running").fill_null(False)
         & (pl.col("timestamp") < pl.col("stop"))).alias("hvac_running")
    )

    row = stores.filter(pl.col("store_id") == site).row(0, named=True)
    oh, om = map(int, row["open_time"].split(":"))
    ch, cm = map(int, row["close_time"].split(":"))
    win = state.filter(
        pl.col("timestamp").is_between(start, stop) & pl.col("hvac_running")
    )
    tod = win["timestamp"].dt.time()
    open_bound = time((oh - GRACE_H) % 24, om)
    close_bound = time((ch + GRACE_H) % 24, cm)
    mask = [t < open_bound or t >= close_bound for t in tod]
    win = win.filter(pl.Series(mask))
    total = win["electricity_kwh"].sum()
    excess = win.with_columns(
        (pl.col("electricity_kwh") - baseload).clip(lower_bound=0).alias("excess")
    )["excess"].sum()
    return total, excess


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True, help="contoso-coffee-dummy-data/data のパス")
    args = ap.parse_args()

    hvac, energy, stores, closures = load(args.data)
    intervals = reconstruct_intervals(hvac)
    closed = intervals.filter(pl.col("stop").is_not_null())
    print(f"運転区間: {intervals.height} 本（閉じた区間 {closed.height}）")
    print(f"区間長の中央値: {closed['hours'].median():.2f} h / 99%: {closed['hours'].quantile(0.99):.1f} h")

    long_runs = closed.filter(pl.col("hours") > LONG_RUN_HOURS)
    print(f"{LONG_RUN_HOURS}時間超の区間: {long_runs.height} 本")
    for r in long_runs.iter_rows(named=True):
        print(f"  {r['site_id']} {r['zone']} {r['start']} -> {r['stop']} = {r['hours']:.2f} h"
              f"（重複開始 {r['duplicate_starts']} 件、ルールB検知可能 {r['first_duplicate_start']}）")

    out = outside_hours(intervals, stores, closures)
    print(f"時間外運転の合計: {sum(out.values()):.0f} h（内訳: {out}）")

    if long_runs.height:
        site = long_runs["site_id"][0]
        total, excess = excess_kwh(energy, long_runs, stores, site)
        print(f"時間外コマ合計: {total:,.0f} kWh / ベースロード差引の超過: {excess:,.0f} kWh")
        print(f"金額化（{UNIT_PRICE_JPY}円/kWh 仮置き）: 約 {excess * UNIT_PRICE_JPY:,.0f} 円")


if __name__ == "__main__":
    main()
