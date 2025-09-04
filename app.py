import os
import pandas as pd
import streamlit as st
from datetime import datetime, timezone, timedelta
from supabase import create_client, Client

# =============== App setup ===============
st.set_page_config(page_title="오클락 턱걸이 동호회", page_icon="💪", layout="centered")
KST = timezone(timedelta(hours=9))
ADD_NEW = "➕ 새 이름 추가…"

def need(key: str) -> str:
    if key in st.secrets:
        return st.secrets[key]
    val = os.getenv(key)
    if not val:
        st.error(f"Missing setting: {key}. Add to .streamlit/secrets.toml or environment.")
        st.stop()
    return val

SUPABASE_URL = need("SUPABASE_URL")
SUPABASE_ANON_KEY = need("SUPABASE_ANON_KEY")
sb: Client = create_client(SUPABASE_URL, SUPABASE_ANON_KEY)

# =============== Members data helpers ===============
@st.cache_data(ttl=10)
def load_members(active_only: bool = True) -> pd.DataFrame:
    q = sb.table("members").select("*").order("name", desc=False)
    if active_only:
        q = q.eq("active", True)
    rows = q.execute().data or []
    df = pd.DataFrame(rows)
    if df.empty:
        return pd.DataFrame(columns=["id", "name", "active", "created_at"])
    return df

def add_member(name: str):
    sb.table("members").insert({"name": name.strip()}).execute()
    load_members.clear()
    load_df_all.clear()

def update_members(changes: list[dict]):
    for r in changes:
        sb.table("members").update({
            "name": r["name"].strip(),
            "active": bool(r.get("active", True))
        }).eq("id", r["id"]).execute()
    if changes:
        load_members.clear()
        load_df_all.clear()

def delete_members(ids: list[str]):
    if not ids:
        return
    sb.table("members").delete().in_("id", ids).execute()
    load_members.clear()
    load_df_all.clear()

# =============== Data helpers ===============
@st.cache_data(ttl=10)
def load_df_all() -> pd.DataFrame:
    res = sb.table("pullups").select("*").order("performed_at", desc=True).execute()
    rows = res.data or []
    df = pd.DataFrame(rows)
    if df.empty:
        return pd.DataFrame(columns=["id", "name", "count", "performed_at", "performed_at_kr"])
    df["count"] = pd.to_numeric(df["count"], errors="coerce").fillna(0).astype(int)
    df["performed_at"] = pd.to_datetime(df["performed_at"], utc=True, errors="coerce")
    df["performed_at_kr"] = df["performed_at"].dt.tz_convert("Asia/Seoul")
    return df

def apply_period_filter(df: pd.DataFrame, period: str) -> pd.DataFrame:
    if df.empty:
        return df
    now_kr = pd.Timestamp.now(tz="Asia/Seoul")

    if period == "Today":
        return df[df["performed_at_kr"].dt.date == now_kr.date()]
    elif period == "This month":
        return df[(df["performed_at_kr"].dt.year == now_kr.year) &
                  (df["performed_at_kr"].dt.month == now_kr.month)]
    elif period == "Last 7 days":
        return df[df["performed_at_kr"] >= (now_kr - pd.Timedelta(days=7))]
    else:  # "All time"
        return df

def insert_row(name: str, count: int, dt_local):
    dt_utc = dt_local.astimezone(timezone.utc).isoformat()
    sb.table("pullups").insert({
        "name": name.strip(),
        "count": int(count),
        "performed_at": dt_utc
    }).execute()
    load_df_all.clear()

def update_rows(changes: list[dict]):
    """changes: list of {'id':..., 'name':..., 'count':...} to persist"""
    for r in changes:
        sb.table("pullups").update({
            "name": r["name"].strip(),
            "count": int(r["count"])
        }).eq("id", r["id"]).execute()
    if changes:
        load_df_all.clear()

def delete_rows(ids: list[str]):
    if not ids:
        return
    # batch delete
    sb.table("pullups").delete().in_("id", ids).execute()
    load_df_all.clear()

# =============== Sidebar (Navigation only) ===============
st.sidebar.title("💪 오클락 동호회 운동 기록")

NAV_PAGES = ["기록 & 전체보기", "리더보드", "일일 합계", "회원 관리"]
page = st.sidebar.selectbox("이동", NAV_PAGES, index=0)

if st.sidebar.button("⟳ 새로고침"):
    load_df_all.clear()

# Load all-time data once per run
df_all = load_df_all()
all_names = sorted(df_all["name"].dropna().unique()) if not df_all.empty else []
members_df = load_members(active_only=True)
member_names = sorted(members_df["name"].dropna().unique()) if not members_df.empty else []


# =============== Pages ===============
if page == "기록 & 전체보기":
    st.header("기록하기")

    with st.form("log_form", clear_on_submit=True):
        c1, c2 = st.columns([2, 1])

        if member_names:
            name = c1.selectbox("이름", member_names, key="name_select")
        else:
            st.warning("먼저 **회원 관리**에서 회원을 추가해 주세요.")
            name = ""

        count = c2.number_input("횟수", min_value=0, step=1, value=10)

        now_kst = datetime.now(KST)
        c3, c4 = st.columns(2)
        date = c3.date_input("날짜", value=now_kst.date())
        time_ = c4.time_input("시간", value=now_kst.time().replace(microsecond=0))

        submitted = st.form_submit_button("기록 추가")

    if submitted:
        if not str(name or "").strip():
            st.error("이름을 입력해 주세요.")
        else:
            try:
                dt_local = datetime.combine(date, time_, tzinfo=KST)
                insert_row(name, count, dt_local)
                st.success("기록이 저장되었습니다!")
            except Exception as e:
                st.error(f"저장 실패. Supabase 설정/연결을 확인하세요.\n\n{e}")

    # --- Raw page (edit/delete) — All time, date/time in KST, hide id ---
    st.divider()
    st.subheader("모든 기록 (수정/삭제)")

    if df_all.empty:
        st.info("아직 기록이 없습니다.")
    else:
        view = (
            df_all.sort_values("performed_at_kr", ascending=False)
                  .assign(
                      date=lambda d: d["performed_at_kr"].dt.date,
                      time=lambda d: d["performed_at_kr"].dt.strftime("%H:%M:%S"),
                  )[["id", "date", "time", "name", "count"]]
                  .copy()
        )
        view["Delete"] = False
        view = view.set_index("id")  # hide id but keep for persistence

        edited = st.data_editor(
            view,
            hide_index=True,
            use_container_width=True,
            key="raw_editor",
            column_config={
                "date": st.column_config.DateColumn("날짜(KST)", disabled=True),
                "time": st.column_config.TextColumn("시간(KST)", disabled=True),
                "name": st.column_config.TextColumn("이름"),
                "count": st.column_config.NumberColumn("횟수", min_value=0, step=1),
                "Delete": st.column_config.CheckboxColumn("삭제"),
            },
        )

        colA, colB, colC = st.columns([1, 1, 2])

        if colA.button("💾 수정사항 저장"):
            try:
                before = view[["name", "count"]]
                after = edited[["name", "count"]]
                changed_mask = (before != after).any(axis=1)
                changed_ids = list(after.index[changed_mask])
                changes = [
                    {"id": rid, "name": after.loc[rid, "name"], "count": int(after.loc[rid, "count"])}
                    for rid in changed_ids
                ]
                update_rows(changes)
                st.success(f"{len(changes)}건 저장됨.")
            except Exception as e:
                st.error(f"수정 실패:\n\n{e}")

        if colB.button("🗑️ 선택 행 삭제"):
            try:
                ids_to_delete = edited.index[edited["Delete"] == True].tolist()
                delete_rows(ids_to_delete)
                st.success(f"{len(ids_to_delete)}건 삭제됨.")
            except Exception as e:
                st.error(f"삭제 실패:\n\n{e}")

        # ⬇️ CSV 다운로드 (원하신 위치: 모든 기록 섹션 아래)
        export_df = edited.drop(columns=["Delete"]).reset_index(drop=True)
        csv_raw = export_df.to_csv(index=False).encode("utf-8-sig")
        colC.download_button(
            "⬇️ CSV 내려받기 (모든 기록)",
            data=csv_raw,
            file_name="pullups_raw.csv",
            mime="text/csv"
        )

elif page == "리더보드":
    # 리더보드
    st.header("🏆 리더보드")
    period = st.selectbox("기간", ["All time", "Today", "This month", "Last 7 days"], index=1)  # 기본값을 'This month'로 유지하려면 index=2
    df = apply_period_filter(df_all.copy(), period)


    if df.empty:
        st.info(f"데이터가 없습니다: {period}.")
    else:
        leader = (
            df.groupby("name", as_index=False)["count"].sum().rename(columns={"count": "total"})
        )
        leader["rank"] = leader["total"].rank(method="dense", ascending=False).astype(int)
        leader = leader.sort_values(["total", "name"], ascending=[False, True])[["rank", "name", "total"]]
        st.dataframe(leader, use_container_width=True, hide_index=True)

elif page == "회원 관리":
    st.header("👤 회원 관리")

    # 1) 신규 회원 추가
    with st.form("add_member_form", clear_on_submit=True):
        m_col1, m_col2 = st.columns([3,1])
        new_member = m_col1.text_input("새 회원 이름", placeholder="예: 홍길동")
        submitted_member = m_col2.form_submit_button("추가")
    if submitted_member:
        nm = (new_member or "").strip()
        if not nm:
            st.error("이름을 입력해 주세요.")
        else:
            try:
                add_member(nm)
                st.success(f"'{nm}' 추가되었습니다.")
            except Exception as e:
                # unique 제약(중복) 등 처리
                st.error(f"추가 실패: {e}")

    st.divider()

    # 2) 회원 목록 (이름/활성여부 편집 + 삭제)
    all_members = load_members(active_only=False)
    if all_members.empty:
        st.info("등록된 회원이 없습니다.")
    else:
        view_m = (all_members[["id", "name", "active"]].copy()
                  .sort_values("name"))
        view_m["삭제"] = False
        view_m = view_m.set_index("id")  # id 숨김

        edited_m = st.data_editor(
            view_m,
            hide_index=True,
            use_container_width=True,
            key="members_editor",
            column_config={
                "name": st.column_config.TextColumn("이름"),
                "active": st.column_config.CheckboxColumn("활성"),
                "삭제": st.column_config.CheckboxColumn("삭제"),
            },
        )

        mA, mB = st.columns([1,1])
        if mA.button("💾 변경 저장"):
            try:
                before = view_m[["name", "active"]]
                after = edited_m[["name", "active"]]
                changed_mask = (before != after).any(axis=1)
                changed_ids = list(after.index[changed_mask])
                changes = [
                    {"id": rid,
                     "name": str(after.loc[rid, "name"]),
                     "active": bool(after.loc[rid, "active"])}
                    for rid in changed_ids
                ]
                update_members(changes)
                st.success(f"{len(changes)}건 저장됨.")
            except Exception as e:
                st.error(f"저장 실패: {e}")

        if mB.button("🗑️ 선택 회원 삭제"):
            try:
                ids_to_delete = edited_m.index[edited_m["삭제"] == True].tolist()
                delete_members(ids_to_delete)
                st.success(f"{len(ids_to_delete)}건 삭제됨.")
            except Exception as e:
                st.error(f"삭제 실패: {e}")

else:  # "그래프"
    st.header("📈 그래프")

    if df_all.empty:
        st.info("아직 기록이 없습니다.")
    else:
        # 기간 선택만 (이름 선택 제거, 전체합계 제거)
        today_kr = pd.Timestamp.now(tz="Asia/Seoul").date()
        default_start = (pd.Timestamp.now(tz="Asia/Seoul") - pd.Timedelta(days=30)).date()
        date_range = st.date_input("기간 선택", value=(default_start, today_kr))

        df = df_all.copy()
        if isinstance(date_range, (list, tuple)) and len(date_range) == 2:
            start_date, end_date = date_range
            df = df[(df["performed_at_kr"].dt.date >= start_date) &
                    (df["performed_at_kr"].dt.date <= end_date)]

        if df.empty:
            st.info("선택한 기간에 데이터가 없습니다.")
        else:
            daily = (
                df.assign(date=df["performed_at_kr"].dt.date)
                  .groupby(["date", "name"], as_index=False)["count"].sum()
            )
            pivot = daily.pivot(index="date", columns="name", values="count").fillna(0).sort_index()

            st.subheader("데이터 테이블")
            st.dataframe(pivot, use_container_width=True)

            st.subheader("라인차트")
            st.line_chart(pivot)

