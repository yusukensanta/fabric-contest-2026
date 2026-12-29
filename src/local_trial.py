"""ローカル試算：空調の「停止欠落」検知と回避できた損失の金額化（pandas版）

Fabric Notebook（fabric/nb_02_detect）と同じロジックを、Fabric の外で
再現・検証するためのスクリプト。入力は Contoso Coffee ダミーデータ。

使い方:
    python local_trial.py --data /path/to/contoso-coffee-dummy-data/data

期待値（tests/expected_values.md）:
    運転区間 14,296本 / 16時間超は S10 の 588.75時間のみ
    超過 約654 kWh / 30円換算 約19,600円
"""
import argparse
import glob

import pandas as pd

UNIT_PRICE_JPY = 30  # 電力単価の仮置き（円/kWh）。前提として記事・READMEに明記する
LONG_RUN_HOURS = 16  # これを超える運転区間を「停止欠落」として検知する


def load(data_dir: str):
    hvac = pd.read_csv(
        f"{data_dir}/05_facility_energy/hvac_settings_log.csv",
        parse_dates=["event_time"],
    )
    energy = pd.concat(
        [
            pd.read_csv(f, parse_dates=["timestamp"])
            for f in sorted(
                glob.glob(f"{data_dir}/05_facility_energy/energy_usage_30min/*.csv")
            )
        ],
        ignore_index=True,
    )
    stores = pd.read_csv(f"{data_dir}/01_retail_ec/stores.csv")
    closures = pd.read_csv(f"{data_dir}/01_retail_ec/store_closures.csv")
    return hvac, energy, stores, closures


def reconstruct_intervals(hvac: pd.DataFrame) -> pd.DataFrame:
    """運転開始→運転停止をペアにして運転区間を復元する。

    停止が来ないまま次の開始が来た場合、区間は継続中として扱い、
    重複した開始は duplicate_starts として数える（＝停止欠落の指紋）。
    """
    intervals = []
    for (site, zone), g in hvac.sort_values("event_time").groupby(["site_id", "zone"]):
        open_time, dup = None, 0
        for ev in g.itertuples():
            if ev.event_type == "運転開始":
                if open_time is None:
                    open_time, dup = ev.event_time, 0
                else:
                    dup += 1
            elif ev.event_type == "運転停止" and open_time is not None:
                intervals.append(
                    dict(site_id=site, zone=zone, start=open_time, stop=ev.event_time,
                         hours=(ev.event_time - open_time).total_seconds() / 3600,
                         duplicate_starts=dup)
                )
                open_time, dup = None, 0
        if open_time is not None:  # 閉じていない区間（データ期間末尾）
            intervals.append(
                dict(site_id=site, zone=zone, start=open_time, stop=pd.NaT,
                     hours=float("nan"), duplicate_starts=dup)
            )
    return pd.DataFrame(intervals)


FULL_CLOSURE_TYPES = ["年始休業", "臨時休業", "改装休業"]  # 短縮営業は含めない（空調も短縮スケジュールに従うため）


def outside_hours(intervals: pd.DataFrame, stores: pd.DataFrame,
                  closures: pd.DataFrame, grace_h: int = 1) -> pd.DataFrame:
    """店舗の営業時間（前後 grace_h 時間の猶予）の外に重なる運転時間を数える。"""
    hours = stores.set_index("store_id")[["open_time", "close_time"]]
    full = closures[closures.closure_type.isin(FULL_CLOSURE_TYPES)]
    closed_days = set(zip(full.store_id, full.date.astype(str)))
    rows = []
    for iv in intervals.dropna(subset=["stop"]).itertuples():
        if iv.site_id not in hours.index:
            continue
        o = pd.Timestamp(f"2000-01-01 {hours.at[iv.site_id, 'open_time']}") - pd.Timedelta(hours=grace_h)
        c = pd.Timestamp(f"2000-01-01 {hours.at[iv.site_id, 'close_time']}") + pd.Timedelta(hours=grace_h)
        t, total = iv.start, 0.0
        while t < iv.stop:
            nxt = min(iv.stop, (t + pd.Timedelta(days=1)).normalize())
            seg = (nxt - t).total_seconds() / 3600
            tod_o = pd.Timestamp(f"2000-01-01 {t.time()}")
            if (iv.site_id, str(t.date())) in closed_days:
                total += seg  # 休業日は全時間帯が時間外
            else:
                day_open = t.normalize() + (o - pd.Timestamp("2000-01-01"))
                day_close = t.normalize() + (c - pd.Timestamp("2000-01-01"))
                inside = max(0.0, (min(nxt, day_close) - max(t, day_open)).total_seconds() / 3600)
                total += seg - inside
            t = nxt
        if total > 0:
            rows.append(dict(site_id=iv.site_id, start=iv.start, stop=iv.stop,
                             outside_hours=total))
    return pd.DataFrame(rows)


def excess_kwh(energy: pd.DataFrame, site: str, start, stop,
               stores: pd.DataFrame, grace_h: int = 1) -> tuple[float, float]:
    """事故区間の「時間外コマ」について、ベースロード差し引きの超過電力を出す。

    時間外コマ＝営業時間（前後 grace_h 時間の猶予）の外にある30分コマ。
    ベースロードは同店の 2:00〜4:00 コマの中央値（事故期間を除く）。
    戻り値は (時間外コマ合計 kWh, 超過 kWh)。
    """
    e = energy[energy.site_id == site]
    base_mask = e.timestamp.dt.hour.isin([2, 3]) & ~e.timestamp.between(start, stop)
    baseload = e.loc[base_mask, "electricity_kwh"].median()
    row = stores[stores.store_id == site].iloc[0]
    o = pd.Timestamp(f"2000-01-01 {row.open_time}") - pd.Timedelta(hours=grace_h)
    c = pd.Timestamp(f"2000-01-01 {row.close_time}") + pd.Timedelta(hours=grace_h)
    win = e[e.timestamp.between(start, stop)].copy()
    tod = win.timestamp.dt.strftime("%H:%M")
    win = win[(tod < o.strftime("%H:%M")) | (tod >= c.strftime("%H:%M"))]
    total = win.electricity_kwh.sum()
    excess = (win.electricity_kwh - baseload).clip(lower=0).sum()
    return total, excess


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True, help="contoso-coffee-dummy-data/data のパス")
    args = ap.parse_args()

    hvac, energy, stores, closures = load(args.data)
    intervals = reconstruct_intervals(hvac)
    closed = intervals.dropna(subset=["stop"])
    print(f"運転区間: {len(intervals)} 本（閉じた区間 {len(closed)}）")
    print(f"区間長の中央値: {closed.hours.median():.2f} h / 99%: {closed.hours.quantile(0.99):.1f} h")

    long_runs = closed[closed.hours > LONG_RUN_HOURS]
    print(f"{LONG_RUN_HOURS}時間超の区間: {len(long_runs)} 本")
    for r in long_runs.itertuples():
        print(f"  {r.site_id} {r.zone} {r.start} -> {r.stop} = {r.hours:.2f} h"
              f"（重複開始 {r.duplicate_starts} 件）")

    out = outside_hours(intervals, stores, closures)
    print(f"時間外運転の合計: {out.outside_hours.sum():.0f} h"
          f"（内訳: {out.groupby('site_id').outside_hours.sum().to_dict()}）")

    if len(long_runs):
        r = long_runs.iloc[0]
        total, excess = excess_kwh(energy, r.site_id, r.start, r.stop, stores)
        print(f"時間外コマ合計: {total:,.0f} kWh / ベースロード差引の超過: {excess:,.0f} kWh")
        print(f"金額化（{UNIT_PRICE_JPY}円/kWh 仮置き）: 約 {excess * UNIT_PRICE_JPY:,.0f} 円")


if __name__ == "__main__":
    main()
