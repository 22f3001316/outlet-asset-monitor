from pathlib import Path
import shutil
import duckdb
import pandas as pd
import streamlit as st
from ingest import DB_PATH, load_excel_to_duckdb

st.set_page_config(page_title="Petrol Pump Asset Monitor", layout="wide")
SNAPSHOT_PATH = Path(DB_PATH).parent / "_read_snapshot.duckdb"


def get_fresh_conn():
    """Copy main DB to a read snapshot so ingest.py never hits Windows file locks."""
    db_path = Path(DB_PATH)
    if not db_path.exists():
        return None
    if not SNAPSHOT_PATH.exists() or db_path.stat().st_mtime > SNAPSHOT_PATH.stat().st_mtime:
        shutil.copy2(db_path, SNAPSHOT_PATH)
    return duckdb.connect(str(SNAPSHOT_PATH), read_only=True)


st.title("Offline Petrol Pump Asset Monitor")

with st.sidebar:
    st.header("Data & Ingestion")
    uploaded = st.file_uploader("Upload Fixed Assets (.xlsx / .csv)", type=["xlsx", "xls", "csv"])
    if uploaded and st.button("Process Uploaded File"):
        raw_path = Path(DB_PATH).parent.parent / "raw" / uploaded.name
        raw_path.parent.mkdir(parents=True, exist_ok=True)
        raw_path.write_bytes(uploaded.getbuffer())
        with st.spinner(f"Ingesting {uploaded.name}..."):
            count = load_excel_to_duckdb(raw_path, DB_PATH)
        st.success(f"Loaded {count:,} rows from {uploaded.name}!")
        st.rerun()

    local_path_str = st.text_input("Or local file path (for 200MB–2GB+ files)", value="")
    if st.button("Ingest Local Path") and local_path_str.strip():
        with st.spinner("Ingesting local file..."):
            count = load_excel_to_duckdb(local_path_str.strip(), DB_PATH)
        st.success(f"Loaded {count:,} rows from local path!")
        st.rerun()

    st.divider()
    search_by = st.radio("Search Outlet By", ["Customer No. (410 series)", "MRN No."])
    query_val = st.text_input("Outlet Code", value="41012780").strip()

con = get_fresh_conn()
if con is None:
    st.info("No database found yet. Upload an Excel/CSV file or run `python src\\ingest.py`.")
    st.stop()

tab_fleet, tab_outlet = st.tabs(["Fleet Overview (410 Outlets)", "Single Outlet Lookup"])

with tab_fleet:
    fleet_df = con.execute(
        """
        SELECT
            customer_code,
            ANY_VALUE("Name of customer") AS outlet_name,
            COUNT(*) AS total_assets,
            ROUND(COALESCE(SUM("Gross Block"), 0), 0) AS gross_block,
            ROUND(COALESCE(SUM("Net Book Value"), 0), 0) AS net_book_value,
            SUM(CASE WHEN asset_status = 'CRITICAL: REPLACE TANK (20+ YRS)' THEN 1 ELSE 0 END) AS critical_tanks,
            SUM(CASE WHEN asset_status IN ('EXPIRED / ZERO VALUE', 'FULLY DEPRECIATED') THEN 1 ELSE 0 END) AS expired_or_zero,
            SUM(CASE WHEN asset_status = 'NON-DEPRECIABLE / LAND' THEN 1 ELSE 0 END) AS land_rows
        FROM assets
        WHERE is_410_outlet = TRUE
        GROUP BY customer_code
        ORDER BY critical_tanks DESC, expired_or_zero DESC
        """
    ).df()

    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Active 410 Outlets", f"{len(fleet_df):,}")
    k2.metric("Total Critical Tanks (20+ Yrs)", f"{int(fleet_df['critical_tanks'].sum()):,}")
    k3.metric("Expired / Zero-Value Items", f"{int(fleet_df['expired_or_zero'].sum()):,}")
    k4.metric("Total Fleet NBV (₹)", f"{fleet_df['net_book_value'].sum():,.0f}")

    st.bar_chart(
        fleet_df.head(10).set_index("outlet_name")[["critical_tanks", "expired_or_zero"]],
        height=260,
    )
    st.dataframe(fleet_df, use_container_width=True, hide_index=True)

with tab_outlet:
    col_name = "customer_code" if "Customer" in search_by else "mrn_no"
    outlet_df = con.execute(f"SELECT * FROM assets WHERE {col_name} = ?", [query_val]).df()
    if outlet_df.empty:
        st.warning(f"No rows found for {search_by}: `{query_val}`")
        st.stop()

    names = outlet_df["Name of customer"].dropna()
    outlet_name = names.iloc[0] if not names.empty else "Unknown Outlet"
    st.subheader(f"{outlet_name} ({query_val})")

    action_mask = outlet_df["asset_status"].isin(
        ["CRITICAL: REPLACE TANK (20+ YRS)", "EXPIRED / ZERO VALUE", "FULLY DEPRECIATED"]
    )
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Total Assets", f"{len(outlet_df):,}")
    c2.metric("Gross Block (₹)", f"{outlet_df['Gross Block'].fillna(0).sum():,.0f}")
    c3.metric("Net Book Value (₹)", f"{outlet_df['Net Book Value'].fillna(0).sum():,.0f}")
    c4.metric("Action / Zeroed / Tanks", f"{int(action_mask.sum()):,}")

    # Pre-Installation Check
    st.markdown("### Pre-Installation Check")
    check_types = sorted(outlet_df["Asset Class Description"].dropna().unique())
    default_idx = check_types.index("Storage Tanks & inst") if "Storage Tanks & inst" in check_types else 0
    check_type = st.selectbox("Planning to install", check_types, index=default_idx)
    matches = outlet_df[outlet_df["Asset Class Description"] == check_type]
    old_matches = matches[
        matches["asset_status"].isin(
            ["CRITICAL: REPLACE TANK (20+ YRS)", "EXPIRED / ZERO VALUE", "FULLY DEPRECIATED"]
        )
    ]
    if not old_matches.empty:
        st.error(f"Found {len(old_matches)} old/expired **{check_type}** item(s) to remove or replace first.")
        st.dataframe(
            old_matches[["Main Asset", "Asset Description", "cap_date", "age_years", "Net Book Value", "asset_status"]],
            use_container_width=True,
            hide_index=True,
        )
    elif not matches.empty:
        st.info(f"Found {len(matches)} existing active **{check_type}** item(s) at this outlet.")
    else:
        st.success(f"No existing **{check_type}** found at this outlet.")

    # Full Register + Exports
    st.markdown("### Outlet Asset Register")
    statuses = sorted(outlet_df["asset_status"].dropna().unique())
    status_filter = st.multiselect("Filter by Status", options=statuses, default=statuses)
    filtered = outlet_df[outlet_df["asset_status"].isin(status_filter)]

    display_cols = [
        "Main Asset", "FA CLASS", "Asset Class Description", "Asset Description",
        "cap_date", "age_years", "Useful Life (YRS)", "zero_val_date",
        "Gross Block", "Net Book Value", "asset_status",
    ]
    st.dataframe(filtered[display_cols], use_container_width=True, hide_index=True)

    b1, b2 = st.columns(2)
    b1.download_button(
        "Download Filtered Register (CSV)",
        filtered[display_cols].to_csv(index=False),
        file_name=f"outlet_{query_val}_assets.csv",
        mime="text/csv",
    )
    action_df = outlet_df[action_mask][display_cols]
    b2.download_button(
        "Download Action / Replacement Checklist (CSV)",
        action_df.to_csv(index=False),
        file_name=f"outlet_{query_val}_replacement_checklist.csv",
        mime="text/csv",
    )

con.close()