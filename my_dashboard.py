"""날씨 × 카드 소비 대시보드 (수강생용)

실행: python -m streamlit run my_dashboard.py

- 데이터: data/weather_daily.csv (오픈 메테오 재분석 날씨) + data/card_daily.csv (가상 카드 소비)
- 조인 키: (date, region)
- 비 오는 날: 일강수량(rainfall) 3mm 이상, 맑은 날: 그 외(3mm 미만)인 날
- 소비지수: 지역 · 업종별 2025년 평균 소비금액 = 100
- 비 오는 날 증감률: 단순 비교 + 같은 지역 · 같은 달 · 같은 평일/주말끼리 비교(통제 비교)
"""
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import requests
import streamlit as st
from plotly.subplots import make_subplots

from regions import REGIONS

HERE = Path(__file__).parent
RAIN_MM = 3.0
GEOJSON_URL = ("https://raw.githubusercontent.com/southkorea/southkorea-maps/master/"
               "kostat/2013/json/skorea_provinces_geo_simple.json")

# 색: 범주형 1~3번 슬롯(파랑 · 주황 · 청록), 발산형은 빨강 ↔ 회색(100) ↔ 파랑
BLUE, ORANGE, AQUA = "#257de0", "#f47230", "#00b894"
GRAY, INK, INK2, GRID = "#b4b4b4", "#191919", "#666666", "#e7e7e7"
DIVERGING = [[0.0, "#ec4647"], [0.5, "#efefef"], [1.0, BLUE]]
WEATHER_VARS = {"rainfall": "일강수량 (mm)", "temp": "평균기온 (℃)", "humidity": "평균 상대습도 (%)"}

st.set_page_config(page_title="날씨 × 카드 소비 대시보드", page_icon="🌧️", layout="wide")


# ───────────────────────── 데이터 ─────────────────────────
@st.cache_data
def load_data() -> pd.DataFrame:
    weather = pd.read_csv(HERE / "data" / "weather_daily.csv")
    card = pd.read_csv(HERE / "data" / "card_daily.csv")
    df = card.merge(weather, on=["date", "region"], how="inner", validate="many_to_one")
    if len(df) != len(card):
        raise ValueError(f"조인 후 행 수가 다릅니다: 카드 {len(card)}행 → 조인 {len(df)}행")
    df["date"] = pd.to_datetime(df["date"])
    df["rainy"] = df["rainfall"] >= RAIN_MM
    df["month"] = df["date"].dt.month
    df["weekend"] = df["date"].dt.day_of_week >= 5
    # 소비지수는 필터와 상관없이 지역 · 업종별 전체 기간 평균 = 100 으로 고정
    df["idx"] = df["amount"] / df.groupby(["region", "industry"])["amount"].transform("mean") * 100
    return df


@st.cache_data(show_spinner=False)
def load_geojson() -> dict | None:
    try:
        r = requests.get(GEOJSON_URL, timeout=10)
        r.raise_for_status()
        return r.json()
    except (requests.RequestException, ValueError):
        return None


def rain_effect(data: pd.DataFrame, by: str) -> pd.DataFrame:
    """`by` 그룹별 비 오는 날 증감률(%) — 단순 비교와 통제 비교."""
    rows = []
    for key, g in data.groupby(by):
        simple = g.loc[g.rainy, "idx"].mean() / g.loc[~g.rainy, "idx"].mean() - 1
        # 같은 지역 · 업종 · 달 · 평일/주말 칸 안에서만 비교하고, 비 오는 날 수로 가중평균
        cell = (g.groupby(["region", "industry", "month", "weekend", "rainy"])["idx"]
                 .agg(["mean", "size"]).unstack("rainy"))
        if ("mean", True) not in cell or ("mean", False) not in cell:
            continue
        cell = cell.dropna()
        rain_m, dry_m, n_rain = cell[("mean", True)], cell[("mean", False)], cell[("size", True)]
        ctrl = ((rain_m - dry_m) * n_rain).sum() / (dry_m * n_rain).sum()
        rows.append({by: key, "simple": simple * 100, "controlled": ctrl * 100,
                     "rows": len(g), "rainy_rows": int(g.rainy.sum()), "cells": len(cell)})
    return pd.DataFrame(rows)


def base_layout(fig: go.Figure, height: int) -> go.Figure:
    fig.update_layout(
        height=height, template="plotly_white", margin=dict(l=10, r=10, t=30, b=10),
        font=dict(family="system-ui, -apple-system, 'Segoe UI', sans-serif", color=INK2, size=13),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, x=0), hoverlabel=dict(font_size=13),
    )
    fig.update_xaxes(gridcolor=GRID, linecolor="#c2c2c2")
    fig.update_yaxes(gridcolor=GRID, linecolor="#c2c2c2")
    return fig


def signed(v: float) -> str:
    return f"{v:+.1f}%"


def won(v: float) -> str:
    return f"{v / 1e12:,.1f}조 원" if v >= 1e12 else f"{v / 1e8:,.0f}억 원"


def count(v: float) -> str:
    return f"{v / 1e8:,.2f}억 건" if v >= 1e8 else f"{v / 1e4:,.0f}만 건"


df = load_data()
ALL_REGIONS = list(REGIONS)
ALL_INDUSTRIES = sorted(df["industry"].unique())

# ───────────────────────── 사이드바 ─────────────────────────
with st.sidebar:
    st.header("필터")
    sel_regions = st.multiselect("지역", ALL_REGIONS, default=ALL_REGIONS)
    sel_inds = st.multiselect("업종", ALL_INDUSTRIES, default=ALL_INDUSTRIES)
    if not sel_regions or not sel_inds:
        st.warning("지역과 업종을 하나 이상 고르세요.")
        st.stop()
    focus = st.selectbox("심층 분석 업종", sel_inds,
                         index=sel_inds.index("배달") if "배달" in sel_inds else 0)
    st.divider()
    st.caption(f"비 오는 날 = 일강수량 {RAIN_MM:g}mm 이상 · 맑은 날 = 그 외\n\n"
               "소비지수 = 지역 · 업종별 2025년 평균 = 100")

f = df[df.region.isin(sel_regions) & df.industry.isin(sel_inds)]
fx = f[f.industry == focus]
effects = rain_effect(f, "industry").sort_values("controlled")

# ───────────────────────── 제목 · 기준 ─────────────────────────
st.title("🌧️ 날씨 × 카드 소비 대시보드")
st.caption(
    f"기준: {f.date.min():%Y-%m-%d} ~ {f.date.max():%Y-%m-%d} · 시도 {f.region.nunique()}개 · "
    f"업종 {f.industry.nunique()}개 · 조인 후 {len(f):,}행 (비 오는 날 {int(f.rainy.sum()):,}행) · "
    "날씨: 오픈 메테오 재분석 자료 · 카드 소비: 실습용 가상 데이터"
)

# ───────────────────────── KPI ─────────────────────────
total_amt, total_tx = f.amount.sum(), f.tx_count.sum()
top = effects.loc[effects.controlled.abs().idxmax()]
k1, k2, k3, k4 = st.columns(4)
k1.metric("총 소비금액", won(total_amt))
k2.metric("승인 건수", count(total_tx))
k3.metric("객단가", f"{total_amt / total_tx:,.0f}원")
k4.metric("비 오는 날 증감률 최대 업종", f"{top.industry} {signed(top.controlled)}",
          help="같은 지역 · 같은 달 · 같은 평일/주말끼리 비교한 값. 아래 숫자는 단순 비교.")
k4.caption(f"단순 비교 {signed(top.simple)}")

st.divider()

# ───────────────────────── 지도 ─────────────────────────
left, right = st.columns([1, 1.15])
with left:
    st.subheader(f"시도별 {focus} 소비지수")
    weather_state = st.radio("날씨", ["맑은 날", "비 오는 날"], horizontal=True, label_visibility="collapsed")
    reg = (fx.groupby(["region", "rainy"])["idx"].mean().unstack("rainy")
             .rename(columns={False: "맑은 날", True: "비 오는 날"}))
    reg["n_rain"] = fx.groupby("region").rainy.sum()
    reg = reg.reset_index()
    reg["geo"] = reg.region.map(lambda r: REGIONS[r]["geo"])
    reg["lat"] = reg.region.map(lambda r: REGIONS[r]["lat"])
    reg["lon"] = reg.region.map(lambda r: REGIONS[r]["lon"])
    reg["value"] = reg[weather_state]
    # 두 상태에서 같은 색 범위를 써야 토글했을 때 비교가 된다
    span = max(np.nanmax(np.abs(reg[["맑은 날", "비 오는 날"]].to_numpy() - 100)), 1)
    color_kw = dict(color="value", color_continuous_scale=DIVERGING, range_color=(100 - span, 100 + span),
                    hover_name="region", hover_data={"value": ":.1f", "n_rain": True, "geo": False,
                                                     "lat": False, "lon": False})
    labels = {"value": "소비지수", "n_rain": "비 오는 날 수"}
    geojson = load_geojson()
    if geojson is not None:
        fig = px.choropleth(reg, geojson=geojson, locations="geo", featureidkey="properties.name",
                            labels=labels, **color_kw)
        fig.update_traces(marker_line_color="#ffffff", marker_line_width=1)
    else:
        fig = px.scatter_geo(reg, lat="lat", lon="lon", size=[18] * len(reg), labels=labels, **color_kw)
    fig.add_trace(go.Scattergeo(lat=reg.lat, lon=reg.lon, mode="text", hoverinfo="skip", showlegend=False,
                                text=[f"{r}<br>{v:.0f}" for r, v in zip(reg.region, reg.value)],
                                textfont=dict(size=11, color=INK)))
    fig.update_geos(fitbounds="locations", visible=False)
    fig.update_layout(coloraxis_colorbar=dict(title="지수", thickness=12))
    st.plotly_chart(base_layout(fig, 520), width="stretch")
    if geojson is None:
        st.caption("시도 경계 파일을 받지 못해 관측 지점 위치로 표시했습니다.")
    st.caption("100 = 그 지역 평균. 비 오는 날은 여름 · 가을에 몰려 있어 계절 효과가 섞여 있습니다. "
               "계절을 뺀 비교는 아래 막대 차트를 보세요.")

# ───────────────────────── 주간 소비 · 강수량 ─────────────────────────
with right:
    st.subheader("주간 소비와 주간 강수량")
    wk = f.assign(week=f.date.dt.to_period("W-SUN").dt.start_time)
    days = wk.groupby("week").date.nunique()
    full_weeks = days[days == 7].index  # 1월 첫 주 · 12월 마지막 주처럼 7일이 안 되는 주는 뺀다
    wk = wk[wk.week.isin(full_weeks)]
    amt_w = wk.groupby("week").amount.sum() / 1e8
    rain_w = (wk.drop_duplicates(["date", "region"]).groupby(["week", "region"]).rainfall.sum()
                .groupby("week").mean())
    fig = make_subplots(rows=2, cols=1, shared_xaxes=True, vertical_spacing=0.08, row_heights=[0.6, 0.4],
                        subplot_titles=("선택 지역 · 업종 주간 소비금액 (억 원)", "선택 지역 평균 주간 강수량 (mm)"))
    fig.add_trace(go.Scatter(x=amt_w.index, y=amt_w.values, mode="lines", name="주간 소비금액",
                             line=dict(color=ORANGE, width=2),
                             hovertemplate="%{x|%Y-%m-%d} 주<br>%{y:,.0f}억 원<extra></extra>"), row=1, col=1)
    fig.add_trace(go.Bar(x=rain_w.index, y=rain_w.values, name="주간 강수량", marker_color=BLUE,
                         hovertemplate="%{x|%Y-%m-%d} 주<br>%{y:.1f} mm<extra></extra>"), row=2, col=1)
    fig.update_layout(hovermode="x unified", showlegend=False, bargap=0.25)
    fig.update_annotations(font=dict(size=13, color=INK2), x=0, xanchor="left")
    st.plotly_chart(base_layout(fig, 520), width="stretch")
    st.caption(f"7일이 모두 있는 {len(full_weeks)}주만 표시. 두 지표는 단위가 달라 위아래로 나눠 그렸습니다.")

st.divider()

# ───────────────────────── 산점도 ─────────────────────────
left, right = st.columns([1.15, 1])
with left:
    st.subheader(f"날씨와 {focus} 소비지수")
    var = st.radio("날씨 변수", list(WEATHER_VARS), format_func=WEATHER_VARS.get, horizontal=True,
                   label_visibility="collapsed")
    sc = fx.assign(구분=np.where(fx.rainy, "비 오는 날", "맑은 날"))
    fig = px.scatter(sc, x=var, y="idx", color="구분", opacity=0.45,
                     color_discrete_map={"맑은 날": GRAY, "비 오는 날": BLUE},
                     category_orders={"구분": ["맑은 날", "비 오는 날"]},
                     hover_data={"region": True, "date": "|%Y-%m-%d", var: ":.1f", "idx": ":.1f", "구분": False},
                     labels={var: WEATHER_VARS[var], "idx": "소비지수", "region": "지역", "date": "날짜"})
    fig.update_traces(marker=dict(size=8, line=dict(width=1, color="#ffffff")))
    # 구간 평균선: x를 10개 분위 구간으로 나눠 구간별 평균 소비지수
    bins = pd.qcut(sc[var], 10, duplicates="drop")
    trend = sc.groupby(bins, observed=True).agg(x=(var, "mean"), y=("idx", "mean"))
    fig.add_trace(go.Scatter(x=trend.x, y=trend.y, mode="lines+markers", name="구간 평균",
                             line=dict(color=INK, width=2), marker=dict(size=8),
                             hovertemplate="구간 평균<br>%{x:.1f} → 지수 %{y:.1f}<extra></extra>"))
    fig.add_hline(y=100, line=dict(color="#c2c2c2", width=1, dash="dot"))
    st.plotly_chart(base_layout(fig, 460), width="stretch")
    r = sc[var].corr(sc["idx"])
    st.caption(f"{len(sc):,}개 지역-날짜 · 상관계수 r = {r:+.2f}. 계절 · 요일을 통제하지 않은 단순 관계입니다.")

# ───────────────────────── 업종별 증감률 막대 ─────────────────────────
with right:
    st.subheader("업종별 비 오는 날 증감률")
    fig = go.Figure()
    fig.add_trace(go.Bar(y=effects.industry, x=effects.simple, orientation="h", name="단순 비교",
                         marker_color=GRAY, hovertemplate="%{y} 단순 %{x:+.1f}%<extra></extra>"))
    fig.add_trace(go.Bar(y=effects.industry, x=effects.controlled, orientation="h",
                         name="통제 비교 (같은 지역 · 달 · 평일/주말)", marker_color=BLUE,
                         text=[signed(v) for v in effects.controlled], textposition="outside",
                         textfont=dict(color=INK),
                         hovertemplate="%{y} 통제 %{x:+.1f}%<extra></extra>"))
    fig.add_vline(x=0, line=dict(color="#c2c2c2", width=1))
    lim = max(effects[["simple", "controlled"]].abs().max()) * 1.3
    fig.update_layout(barmode="group", bargap=0.3, bargroupgap=0.08,
                      xaxis=dict(title="맑은 날 대비 비 오는 날 소비지수 (%)", range=[-lim, lim], ticksuffix="%"))
    st.plotly_chart(base_layout(fig, 460), width="stretch")
    with st.expander("표로 보기"):
        st.dataframe(
            effects.sort_values("controlled", ascending=False)
                   .rename(columns={"industry": "업종", "simple": "단순 비교(%)", "controlled": "통제 비교(%)",
                                    "rows": "행 수", "rainy_rows": "비 오는 날 행 수", "cells": "비교 칸 수"})
                   .round(1),
            hide_index=True, width="stretch")

st.divider()

# ───────────────────────── 추천 액션 ─────────────────────────
st.subheader("추천 액션")
up = effects.loc[effects.controlled.idxmax()]
down = effects.loc[effects.controlled.idxmin()]
day = f.drop_duplicates(["date", "region"])
month_rain = day.groupby("month").rainy.mean().mul(100).sort_values(ascending=False)
top_months = month_rain.head(3)
# 선택 업종의 전체 효과 방향(증가/감소)으로, 그 방향이 가장 강한 지역부터 정렬
focus_up = effects.loc[effects.industry == focus, "controlled"].iloc[0] > 0
reg_eff = rain_effect(fx, "region").sort_values("controlled", ascending=not focus_up)

# 선택 범위에 따라 성립하는 액션만 골라 3개를 채운다 (예: 줄어드는 업종이 없으면 2번은 건너뜀)
actions = []
if up.controlled > 0:
    actions.append((
        "비 예보일에 늘어나는 업종을 밀어주세요",
        f"비 오는 날 **{up.industry}** 소비지수가 **{signed(up.controlled)}** (단순 비교 {signed(up.simple)}). "
        "비 오는 날 비율이 높은 달은 " + ", ".join(f"{m}월 {v:.1f}%" for m, v in top_months.items()) + ".",
        f"강수 예보와 연동한 {up.industry} 쿠폰 · 푸시를 "
        f"{', '.join(f'{m}월' for m in top_months.index)}에 먼저 시험해 볼 만합니다."))
if down.controlled < 0:
    actions.append((
        "비 오는 날 줄어드는 업종은 예산을 옮기세요",
        f"비 오는 날 **{down.industry}** 소비지수가 **{signed(down.controlled)}** (단순 비교 {signed(down.simple)}).",
        f"{down.industry} 광고는 비 오는 날 노출을 줄이고 맑은 날로 옮기거나, "
        "비 오는 날엔 온라인 · 배달 채널 쿠폰으로 바꾸는 편이 효율적일 수 있습니다."))
if len(reg_eff) >= 3:
    top3 = reg_eff.head(3)
    direction = "늘어나는" if focus_up else "줄어드는"
    actions.append((
        f"{focus}: 비 효과가 큰 지역부터 공략하세요",
        f"{focus} 비 오는 날 증감률이 가장 큰 지역: "
        + ", ".join(f"**{r.region} {signed(r.controlled)}**" for r in top3.itertuples())
        + f" (선택 지역 범위 {signed(reg_eff.controlled.min())} ~ {signed(reg_eff.controlled.max())}).",
        f"{focus} 소비가 비 올 때 가장 크게 {direction} 이 지역들에서 날씨 연동 캠페인을 먼저 시작하면 "
        "효과를 확인하기 쉬울 것입니다."))
gap = effects.assign(gap=(effects.controlled - effects.simple).abs()).sort_values("gap").iloc[-1]
actions.append((
    "성과는 같은 달 · 같은 요일끼리 비교하세요",
    f"비 오는 날의 {day[day.rainy].month.between(6, 10).mean() * 100:.0f}%가 6~10월, "
    f"{day[day.rainy].weekend.mean() * 100:.0f}%가 주말입니다. "
    f"**{gap.industry}**는 단순 비교 {signed(gap.simple)}, 통제 비교 {signed(gap.controlled)}로 차이가 가장 큽니다.",
    "날씨 연동 캠페인 성과를 비 온 날과 안 온 날로만 비교하면 계절 · 요일 효과가 섞여 잘못 판단할 수 있습니다."))
actions = actions[:3]

for col, (title, fact, guess) in zip(st.columns(3), actions):
    with col.container(border=True):
        st.markdown(f"**{title}**")
        st.markdown(f"**[확인된 사실]** {fact}")
        st.markdown(f"**[추정]** {guess}")

st.caption(
    "한계: 카드 소비는 업종별 날씨 효과를 넣어 만든 실습용 가상 데이터라 실제 소비자 행동의 증거가 아니고, "
    "금액을 실제 시장 규모로 해석하지 않습니다. 날씨는 오픈 메테오 재분석(모델 추정) 자료라 "
    "기상청 관측값과 다를 수 있습니다. 주말은 토 · 일만 보고 공휴일은 따로 구분하지 않았습니다."
)
