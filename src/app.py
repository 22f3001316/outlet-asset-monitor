import duckdb
import pandas as pd
import streamlit as st
from ingest import load_excel_to_duckdb, DB_PATH

st.set_page_config(page_title="Petrol Pump Asset Monitor", layout="wide")
st.title("⛽ Offline Petrol Pump Asset Monitor")

@st.cache_resource
def get_conn():
    return duckdb.connect(DB_PATH, read_only=True)

# Sidebar: Re-upload / refresh data
with st.sidebar:
    st.header("Data Upload")
    uploaded = st.file_uploader("Update Fixed Assets Excel (.xlsx)", type=["xlsx"])
    if uploaded:
        with open("uploaded_assets.xlsx", "wb") as f:
            f.write(uploaded.getbuffer())
        load_excel_to_duckdb("uploaded_assets.xlsx", DB_PATH)
        st.cache_resource.clear()
        st.success("Database updated!")

    search_by = st.radio("Search Outlet By:", ["Customer No. (410 series)", "MRN No."])
    query_val = st.text_input("Enter Code (e.g. 41012780 or 1005541)", value="41012780").strip()

con = get_conn()
col_name = "customer_code" if "Customer" in search_by else "mrn_no"

outlet_df = con.execute(
    f"SELECT * FROM assets WHERE {col_name} = ?", [query_val]
).df()

if outlet_df.empty:
    st.warning(f"No assets found for {search_by}: `{query_val}`")
    st.stop()

outlet_name = outlet_df["Name of customer"].dropna().iloc[0] if not outlet_df["Name of customer"].dropna().empty else "Unknown Outlet"
st.subheader(f"{outlet_name} (`{query_val}`)")

# KPI Metrics
c1, c2, c3, c4 = st.columns(4)
c1.metric("Total Assets", f"{len(outlet_df):,}")
c2.metric("Gross Block (₹)", f"{outlet_df['Gross Block'].sum():,.0f}")
c3.metric("Net Book Value (₹)", f"{outlet_df['Net Book Value'].sum():,.0f}")
critical_cnt = outlet_df["asset_status"].str.contains("CRITICAL|EXPIRED|FULLY", na=False).sum()
c4.metric("Needs Replacement / Expired", f"{critical_cnt}")

# Pre-Installation Conflict Check (e.g. Tanks)
st.markdown("### Pre-Installation Check")
check_type = st.selectbox("Planning to install:", ["Storage Tanks & inst", "Dispensing Units", "Signage", "Elec. Inst. & Equip"])
matches = outlet_df[outlet_df["Asset Class Description"] == check_type]
old_matches = matches[matches["asset_status"].str.contains("CRITICAL|EXPIRED|FULLY", na=False)]

if not old_matches.empty:
    st.error(f"⚠️ Found {len(old_matches)} old/expired **{check_type}** item(s) that should be removed/replaced first!")
    st.dataframe(old_matches[["Main Asset", "Asset Description", "cap_date", "age_years", "Net Book Value", "asset_status"]])
elif not matches.empty:
    st.info(f"ℹ️ Found {len(matches)} existing active **{check_type}** item(s) at this outlet.")
else:
    st.success(f"✅ No existing **{check_type}** found at this outlet.")

# Full Register with Filter
st.markdown("### Outlet Asset Register")
status_filter = st.multiselect("Filter by Status", options=sorted(outlet_df["asset_status"].unique()), default=sorted(outlet_df["asset_status"].unique()))
filtered = outlet_df[outlet_df["asset_status"].isin(status_filter)]

display_cols = [
    "Main Asset", "FA CLASS", "Asset Class Description", "Asset Description",
    "cap_date", "age_years", "Useful Life (YRS)", "zero_val_date",
    "Gross Block", "Net Book Value", "asset_status"
]
st.dataframe(filtered[display_cols], use_container_width=True)
st.download_button(
    "Download Outlet Report (CSV)",
    filtered[display_cols].to_csv(index=False),
    file_name=f"outlet_{query_val}_assets.csv",
    mime="text/csv",
)