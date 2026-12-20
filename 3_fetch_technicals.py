import os
import io
import time
import zipfile
import datetime
import pandas as pd
import requests
import yfinance as yf
import pytz
from google.cloud import bigquery
from dotenv import load_dotenv

# --- CONFIGURATION ---
load_dotenv()

GCP_PROJECT_ID = "adk-mini-project"
BQ_DATASET = "technicals"
BQ_MASTER_STOCKS_TABLE =  "adk-mini-project.stocks.all_listed_stocks"

START_DATE = "2015-01-01"
SPLIT_THRESHOLD = 0.05  # 5% price difference triggers a redownload
BATCH_LIMIT = 100000     # Push to DB when accumulated rows exceed this
LOOKBACK_DAYS = 7        # Overlap window to self-heal missed trading days
RETRY_PAUSE_SEC = 15     # Cooldown before retrying lagging symbols

if not GCP_PROJECT_ID or not BQ_MASTER_STOCKS_TABLE:
    raise ValueError("Missing GCP project or master stock table in .env file.")

# --- UTILS ---

def get_bq_client():
    return bigquery.Client(project=GCP_PROJECT_ID)

def get_ist_time():
    return datetime.datetime.now(pytz.timezone('Asia/Kolkata'))

# --- DATABASE SETUP & READ LOGIC ---

def ensure_tables_exist(client):
    """Creates the necessary tables in BigQuery if they don't already exist."""
    
    # 1. Ensure the Dataset exists and REMOVE default expirations
    dataset_ref = bigquery.Dataset(f"{GCP_PROJECT_ID}.{BQ_DATASET}")
    dataset_ref.location = "asia-south1" # Change if your dataset is in another region
    
    # Create dataset if it doesn't exist
    dataset = client.create_dataset(dataset_ref, exists_ok=True)
    
    # Force update the dataset to ensure no hidden 60-day default exists
    # CRITICAL: Must clear BOTH expiration settings.
    #   - default_table_expiration_ms: affects ALL tables and views (this was killing our views!)
    #   - default_partition_expiration_ms: affects partitioned table partitions
    dataset.default_table_expiration_ms = None
    dataset.default_partition_expiration_ms = None
    client.update_dataset(dataset, ["default_table_expiration_ms", "default_partition_expiration_ms"])

    # 2. Data Table (NOW PARTITIONED AND CLUSTERED WITH EXPIRATION DISABLED)
    client.query(f"""
        CREATE TABLE IF NOT EXISTS `{GCP_PROJECT_ID}.{BQ_DATASET}.daily_stock_price` (
            symbol_date STRING,
            symbol STRING,
            date DATE,
            open FLOAT64,
            high FLOAT64,
            low FLOAT64,
            close FLOAT64,
            volume INT64
        )
        PARTITION BY DATE_TRUNC(date, MONTH)
        CLUSTER BY symbol
        OPTIONS(
            partition_expiration_days = NULL
        )
    """).result()

    # 3. Log Table
    client.query(f"""
        CREATE TABLE IF NOT EXISTS `{GCP_PROJECT_ID}.{BQ_DATASET}.daily_stock_price_log` (
            symbol STRING,
            last_fetched_date DATE,
            last_close_price FLOAT64,
            status STRING,
            source STRING,
            updated_at TIMESTAMP
        )
    """).result()

def get_symbols_from_db(client):
    """Fetches the master list of active symbols from BigQuery."""
    # Using nse_symbol or symbol depending on your master table structure
    # Adjust 'nse_symbol' below to match your master table's column name if needed
    query = f"SELECT nse_symbol as symbol FROM `{BQ_MASTER_STOCKS_TABLE}` WHERE nse_symbol IS NOT NULL;"
    df = client.query(query).to_dataframe()
    return df['symbol'].unique()

def load_update_log(client):
    """Loads the log from BigQuery into a Pandas DataFrame."""
    query = f"SELECT * FROM `{GCP_PROJECT_ID}.{BQ_DATASET}.daily_stock_price_log`;"
    df = client.query(query).to_dataframe()
    
    if not df.empty:
        df['last_fetched_date'] = pd.to_datetime(df['last_fetched_date']).dt.date
        return df.set_index('symbol')
    else:
        return pd.DataFrame(columns=['symbol', 'last_fetched_date', 'last_close_price', 'status', 'source', 'updated_at']).set_index('symbol')

# --- IN-MEMORY BATCH EXECUTION ---

def flush_batches(client, batch_dfs, batch_logs, symbols_to_delete):
    """Pushes accumulated data to BigQuery using Staging tables and MERGE statements."""
    
    table_data = f"{GCP_PROJECT_ID}.{BQ_DATASET}.daily_stock_price"
    table_log = f"{GCP_PROJECT_ID}.{BQ_DATASET}.daily_stock_price_log"

    try:
        # Stage replacement rows before touching historical prices.
        if batch_dfs:
            master_df = pd.concat(batch_dfs, ignore_index=True)
            staging_table_data = f"{table_data}_staging"
            
            # Load to staging table
            job = client.load_table_from_dataframe(
                master_df, 
                staging_table_data, 
                job_config=bigquery.LoadJobConfig(write_disposition="WRITE_TRUNCATE")
            )
            job.result()

            # Merge staging into main table
            merge_data_query = f"""
                MERGE `{table_data}` T
                USING `{staging_table_data}` S
                ON T.symbol_date = S.symbol_date
                WHEN MATCHED THEN
                    UPDATE SET open = S.open, high = S.high, low = S.low, close = S.close, volume = S.volume
                WHEN NOT MATCHED THEN
                    INSERT (symbol_date, symbol, date, open, high, low, close, volume)
                    VALUES (S.symbol_date, S.symbol, S.date, S.open, S.high, S.low, S.close, S.volume)
            """
            if symbols_to_delete:
                missing = set(symbols_to_delete) - set(master_df['symbol'])
                if missing:
                    raise ValueError(f"Split rebuild has no replacement rows: {sorted(missing)}")
                safe_symbols = [s.replace("'", "''") for s in symbols_to_delete]
                format_strings = ', '.join(f"'{s}'" for s in safe_symbols)
                client.query(f"BEGIN TRANSACTION; DELETE FROM `{table_data}` WHERE symbol IN ({format_strings}); {merge_data_query}; COMMIT TRANSACTION;").result()
            else:
                client.query(merge_data_query).result()
        elif symbols_to_delete:
            raise ValueError("Refusing split delete without staged replacement prices")

        # 3. Execute Bulk Log Upserts via MERGE
        if batch_logs:
            log_df_to_push = pd.DataFrame(batch_logs, columns=[
                'symbol', 'last_fetched_date', 'last_close_price', 'status', 'source', 'updated_at'
            ])
            staging_table_log = f"{table_log}_staging"
            
            # Load to staging table
            job = client.load_table_from_dataframe(
                log_df_to_push, 
                staging_table_log, 
                job_config=bigquery.LoadJobConfig(write_disposition="WRITE_TRUNCATE")
            )
            job.result()

            # Merge staging into main log table
            merge_log_query = f"""
                MERGE `{table_log}` T
                USING `{staging_table_log}` S
                ON T.symbol = S.symbol
                WHEN MATCHED THEN
                    UPDATE SET last_fetched_date = S.last_fetched_date, 
                               last_close_price = S.last_close_price, 
                               status = S.status, 
                               source = S.source, 
                               updated_at = S.updated_at
                WHEN NOT MATCHED THEN
                    INSERT (symbol, last_fetched_date, last_close_price, status, source, updated_at)
                    VALUES (S.symbol, S.last_fetched_date, S.last_close_price, S.status, S.source, S.updated_at)
            """
            client.query(merge_log_query).result()

        print(f"   💾 [BATCH FLUSH] Pushed {sum(len(df) for df in batch_dfs)} rows and {len(batch_logs)} logs to BigQuery.")
        
    except Exception as e:
        print(f"   ❌ [CRITICAL] Batch flush failed: {e}")
        raise e

# --- YFINANCE FETCH LOGIC ---

def fetch_candles_yf_raw(yf_symbol, start_date):
    if isinstance(start_date, datetime.date):
        start_date = start_date.strftime("%Y-%m-%d")

    for attempt in range(2):
        try:
            stock = yf.Ticker(yf_symbol)
            df = stock.history(start=start_date, auto_adjust=True)

            if df.empty:
                return None

            df.reset_index(inplace=True)
            df.columns = [c.lower() for c in df.columns]

            if 'date' not in df.columns and 'index' in df.columns:
                df.rename(columns={'index': 'date'}, inplace=True)

            required_cols = ['date', 'open', 'high', 'low', 'close', 'volume']
            missing = [c for c in required_cols if c not in df.columns]
            if missing:
                return None

            df['date'] = pd.to_datetime(df['date']).dt.date
            s_date_obj = datetime.datetime.strptime(start_date, "%Y-%m-%d").date()
            df = df[df['date'] >= s_date_obj]

            # Clean Data
            df = df[df['close'] > 0.0].copy()
            df['open'] = df['open'].round(2)
            df['high'] = df['high'].round(2)
            df['low'] = df['low'].round(2)
            df['close'] = df['close'].round(2)
            if 'stock splits' not in df.columns:
                df['stock splits'] = 0.0
            df.fillna(0, inplace=True)
            df['volume'] = df['volume'].astype(int)
            df['stock_splits'] = pd.to_numeric(df['stock splits'], errors='coerce').fillna(0.0)

            if df.empty:
                return None

            return df[required_cols + ['stock_splits']]

        except Exception:
            if attempt == 0:
                time.sleep(0.5)
                continue
            return None

def fetch_with_nse_priority(raw_symbol, start_date):
    nse_symbol = f"{raw_symbol}.NS"
    df = fetch_candles_yf_raw(nse_symbol, start_date)
    if df is not None and not df.empty: return df, "NSE"
    
    bse_symbol = f"{raw_symbol}.BO"
    df = fetch_candles_yf_raw(bse_symbol, start_date)
    if df is not None and not df.empty: return df, "BSE"
        
    return None, "FAILED"

# --- NSE OFFICIAL BHAVCOPY FALLBACK (LAST N DAYS) ---

_SERIES_PRIORITY = {"EQ": 0, "BE": 1, "BZ": 2, "SM": 3, "ST": 4}


def fetch_recent_nse_bhavcopy(days_back=LOOKBACK_DAYS):
    """
    Downloads recent NSE PR Bhavcopy archives (PRddmmyy.zip) as an official EOD
    fallback when Yahoo Finance lags or returns NaN for the latest trading day.
    Returns dict[symbol -> DataFrame(date, open, high, low, close, volume)].
    """
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    }
    today_ist = get_ist_time().date()
    per_symbol_frames = {}

    for i in range(days_back):
        target_date = today_ist - datetime.timedelta(days=i)
        if target_date.weekday() >= 5:  # Skip Sat/Sun
            continue
        date_str_short = target_date.strftime("%d%m%y")
        zip_url = f"https://archives.nseindia.com/archives/equities/bhavcopy/pr/PR{date_str_short}.zip"

        try:
            resp = requests.get(zip_url, headers=headers, timeout=15)
            if resp.status_code != 200:
                continue

            with zipfile.ZipFile(io.BytesIO(resp.content)) as z:
                pd_name = next((n for n in z.namelist() if n.lower().startswith("pd") and n.lower().endswith(".csv")), None)
                if not pd_name:
                    continue

                with z.open(pd_name) as f:
                    df = pd.read_csv(f)

            df.columns = df.columns.str.strip().str.upper()
            required = {"SYMBOL", "SERIES", "OPEN_PRICE", "HIGH_PRICE", "LOW_PRICE", "CLOSE_PRICE", "NET_TRDQTY"}
            if not required.issubset(df.columns):
                continue

            df["SYMBOL"] = df["SYMBOL"].astype(str).str.strip()
            df["SERIES"] = df["SERIES"].astype(str).str.strip()
            df = df[df["SERIES"].isin(_SERIES_PRIORITY.keys())].copy()
            if df.empty:
                continue

            df["_prio"] = df["SERIES"].map(_SERIES_PRIORITY)
            df = df.sort_values("_prio").drop_duplicates(subset=["SYMBOL"], keep="first")

            for col in ["OPEN_PRICE", "HIGH_PRICE", "LOW_PRICE", "CLOSE_PRICE", "NET_TRDQTY"]:
                df[col] = pd.to_numeric(df[col], errors="coerce")

            df = df[(df["CLOSE_PRICE"] > 0) & (df["NET_TRDQTY"] > 0)].copy()
            if df.empty:
                continue

            df["date"] = target_date
            df["open"] = df["OPEN_PRICE"].round(2)
            df["high"] = df["HIGH_PRICE"].round(2)
            df["low"] = df["LOW_PRICE"].round(2)
            df["close"] = df["CLOSE_PRICE"].round(2)
            df["volume"] = df["NET_TRDQTY"].fillna(0).astype(int)

            for row in df[["SYMBOL", "date", "open", "high", "low", "close", "volume"]].itertuples(index=False):
                per_symbol_frames.setdefault(row.SYMBOL, []).append({
                    "date": row.date,
                    "open": row.open,
                    "high": row.high,
                    "low": row.low,
                    "close": row.close,
                    "volume": row.volume,
                })
        except Exception as e:
            print(f"   ⚠️ Could not fetch NSE Bhavcopy for {target_date}: {e}")

    result = {}
    for sym, rows in per_symbol_frames.items():
        sym_df = pd.DataFrame(rows).sort_values("date").reset_index(drop=True)
        result[sym] = sym_df

    print(f"--- 📥 Loaded NSE Bhavcopy fallback covering {len(result)} symbols across last {days_back} days ---")
    return result


# --- SYMBOL PROCESSING HELPER ---

_OHLCV_COLS = ['date', 'open', 'high', 'low', 'close', 'volume']


def _merge_nse_fallback(yf_df, nse_df, min_date):
    """Fills any trading days missing from yfinance using official NSE Bhavcopy rows."""
    if nse_df is None or nse_df.empty:
        return yf_df, False

    nse_filtered = nse_df[nse_df['date'] >= min_date]
    if nse_filtered.empty:
        return yf_df, False

    if yf_df is None or yf_df.empty:
        return nse_filtered[_OHLCV_COLS].copy(), True

    existing_dates = set(yf_df['date'])
    missing_rows = nse_filtered[~nse_filtered['date'].isin(existing_dates)]
    if missing_rows.empty:
        return yf_df, False

    combined = pd.concat([yf_df[_OHLCV_COLS], missing_rows[_OHLCV_COLS]], ignore_index=True)
    combined = combined.sort_values('date').reset_index(drop=True)
    return combined, True


def process_symbol(symbol, log_df, nse_recent=None):
    """
    Fetches OHLCV for one symbol with split detection, lookback backfill,
    and official NSE Bhavcopy fallback for lagging latest days.
    Returns (df_to_push, log_tuple, delete_symbol, latest_date_seen).
    """
    nse_df = nse_recent.get(symbol) if nse_recent else None
    has_history = symbol in log_df.index and pd.notna(log_df.loc[symbol, 'last_fetched_date'])

    if has_history:
        last_date = log_df.loc[symbol, 'last_fetched_date']
        last_price_raw = log_df.loc[symbol, 'last_close_price']
        last_price = float(last_price_raw) if not pd.isna(last_price_raw) and last_price_raw is not None else 0.0

        # Fetch a lookback window so missed intermediate days get backfilled via MERGE
        fetch_start = last_date - datetime.timedelta(days=LOOKBACK_DAYS)
        new_data, source = fetch_with_nse_priority(symbol, fetch_start)

        is_split = False
        if new_data is not None and not new_data.empty:
            if 'stock_splits' in new_data.columns and (new_data['stock_splits'] > 0).any():
                print(f"\n      ⚠️ SPLIT EVENT DETECTED in yfinance for {symbol}!")
                is_split = True
            else:
                overlap_row = new_data[new_data['date'] == last_date]
                if not overlap_row.empty and last_price > 0:
                    api_price = float(overlap_row.iloc[0]['close'])
                    if abs(api_price - last_price) / last_price > SPLIT_THRESHOLD:
                        print(f"\n      ⚠️ SPLIT DETECTED for {symbol}! (Old: {last_price:.2f}, New: {api_price:.2f})")
                        is_split = True

        if is_split:
            full_data, source = fetch_with_nse_priority(symbol, START_DATE)
            if full_data is not None and not full_data.empty:
                full_data = full_data[_OHLCV_COLS].copy()
                full_data, used_nse = _merge_nse_fallback(full_data, nse_df, datetime.datetime.strptime(START_DATE, "%Y-%m-%d").date())
                full_data = full_data.drop_duplicates(subset=['date'], keep='last').sort_values('date').reset_index(drop=True)
                if used_nse and source == "FAILED":
                    source = "NSE_PR"
                full_data['symbol'] = symbol
                full_data['symbol_date'] = full_data['symbol'] + "_" + full_data['date'].astype(str)
                new_last_date = full_data.iloc[-1]['date']
                new_last_price = float(full_data.iloc[-1]['close'])
                return full_data, (symbol, new_last_date, new_last_price, "REBUILT", source, get_ist_time()), symbol, new_last_date
            return None, (symbol, last_date, last_price, "ERROR_REBUILD", source, get_ist_time()), None, last_date

        yf_clean = new_data[_OHLCV_COLS].copy() if new_data is not None and not new_data.empty else None
        merged_data, used_nse = _merge_nse_fallback(yf_clean, nse_df, fetch_start)
        if used_nse:
            source = "NSE" if source in ("NSE", "FAILED") else source

        if merged_data is None or merged_data.empty:
            status = "ERROR_FETCH" if source == "FAILED" else "UP_TO_DATE"
            return None, (symbol, last_date, last_price, status, source, get_ist_time()), None, last_date

        merged_data = merged_data.drop_duplicates(subset=['date'], keep='last').sort_values('date').reset_index(drop=True)
        max_fetched = merged_data['date'].max()
        if max_fetched > last_date:
            upsert_rows = merged_data.copy()
            upsert_rows['symbol'] = symbol
            upsert_rows['symbol_date'] = upsert_rows['symbol'] + "_" + upsert_rows['date'].astype(str)
            new_last_price = float(upsert_rows.iloc[-1]['close'])
            return upsert_rows, (symbol, max_fetched, new_last_price, "APPENDED", source, get_ist_time()), None, max_fetched

        return None, (symbol, last_date, last_price, "UP_TO_DATE", source, get_ist_time()), None, last_date

    # --- FIRST TIME FETCH ---
    full_data, source = fetch_with_nse_priority(symbol, START_DATE)
    yf_full = full_data[_OHLCV_COLS].copy() if full_data is not None and not full_data.empty else None
    merged_full, used_nse = _merge_nse_fallback(yf_full, nse_df, datetime.datetime.strptime(START_DATE, "%Y-%m-%d").date())
    if used_nse and source == "FAILED":
        source = "NSE_PR"

    if merged_full is not None and not merged_full.empty:
        merged_full = merged_full.drop_duplicates(subset=['date'], keep='last').sort_values('date').reset_index(drop=True)
        merged_full['symbol'] = symbol
        merged_full['symbol_date'] = merged_full['symbol'] + "_" + merged_full['date'].astype(str)
        new_last_date = merged_full.iloc[-1]['date']
        new_last_price = float(merged_full.iloc[-1]['close'])
        return merged_full, (symbol, new_last_date, new_last_price, "FULL_DOWNLOAD", source, get_ist_time()), None, new_last_date

    return None, (symbol, None, None, "ERROR_NO_DATA", "NONE", get_ist_time()), None, None


# --- MAIN PIPELINE ---

def main():
    print("--- 🚀 High-Speed Batch Technicals Scraper Started ---")
    
    try:
        bq_client = get_bq_client()
        print("Checking/Creating BigQuery Tables...")
        ensure_tables_exist(bq_client)
    except Exception as e:
        print(f"❌ Failed to connect or initialize BigQuery: {e}")
        raise

    symbols_to_fetch = get_symbols_from_db(bq_client)
    
    if len(symbols_to_fetch) == 0:
        print("❌ Error: No symbols found in master table.")
        raise RuntimeError("No symbols found in master table")
        
    print(f"--- 🎯 Found {len(symbols_to_fetch)} symbols to process ---")
    log_df = load_update_log(bq_client)
    nse_recent = fetch_recent_nse_bhavcopy(LOOKBACK_DAYS)
    
    # --- Accumulators for Memory Batching ---
    batch_dfs = []
    batch_logs = []
    symbols_to_delete = []
    batch_row_count = 0
    seen_dates = {}
    failed_symbols = set()
    
    for idx, symbol in enumerate(symbols_to_fetch):
        print(f"[{idx+1}/{len(symbols_to_fetch)}] {symbol}                  ", end="\r") 
        
        try:
            df_out, log_entry, del_sym, latest_dt = process_symbol(symbol, log_df, nse_recent)
            if del_sym:
                symbols_to_delete.append(del_sym)
            if df_out is not None and not df_out.empty:
                batch_dfs.append(df_out)
                batch_row_count += len(df_out)
            batch_logs.append(log_entry)
            if str(log_entry[3]).startswith("ERROR"):
                failed_symbols.add(symbol)
            if latest_dt is not None:
                seen_dates[symbol] = latest_dt
                if log_entry[3] in ("APPENDED", "REBUILT", "FULL_DOWNLOAD"):
                    log_df.loc[symbol, 'last_fetched_date'] = log_entry[1]
                    log_df.loc[symbol, 'last_close_price'] = log_entry[2]

        except Exception as e:
            print(f"\n      ❌ Error on {symbol}: {e}")
            failed_symbols.add(symbol)
            batch_logs.append((symbol, None, None, f"ERROR: {str(e)[:40]}", "NONE", get_ist_time()))
            
        # --- BATCH EXECUTION TRIGGER ---
        if batch_row_count >= BATCH_LIMIT:
            print(f"\n   -> Reached {batch_row_count} rows. Triggering database flush...")
            flush_batches(bq_client, batch_dfs, batch_logs, symbols_to_delete)
            batch_dfs = []
            batch_logs = []
            symbols_to_delete = []
            batch_row_count = 0
            
        time.sleep(0.05)

    # --- FINAL CLEANUP FLUSH ---
    if batch_dfs or batch_logs or symbols_to_delete:
        print(f"\n   -> Final loop finished. Flushing remaining data...")
        flush_batches(bq_client, batch_dfs, batch_logs, symbols_to_delete)

    # --- RETRY PASS FOR LAGGING SYMBOLS ---
    if seen_dates:
        date_counts = pd.Series(list(seen_dates.values())).value_counts()
        target_date = date_counts.index[0]
        # Use the newest trading date if at least 10% of symbols already reached it
        newest_date = max(seen_dates.values())
        if date_counts.get(newest_date, 0) >= max(10, int(0.10 * len(seen_dates))):
            target_date = newest_date

        lagging = [sym for sym, dt in seen_dates.items() if dt < target_date]
        if lagging:
            print(f"\n   ⏳ Found {len(lagging)} symbols behind {target_date}. Cooling down {RETRY_PAUSE_SEC}s and retrying once...")
            time.sleep(RETRY_PAUSE_SEC)
            retry_dfs, retry_logs, retry_deletes = [], [], []
            recovered = 0
            for sym in lagging:
                try:
                    df_out, log_entry, del_sym, latest_dt = process_symbol(sym, log_df, nse_recent)
                    if latest_dt is not None and latest_dt > seen_dates[sym]:
                        recovered += 1
                        failed_symbols.discard(sym)
                        seen_dates[sym] = latest_dt
                        if del_sym:
                            retry_deletes.append(del_sym)
                        if df_out is not None and not df_out.empty:
                            retry_dfs.append(df_out)
                        retry_logs.append(log_entry)
                except Exception as e:
                    print(f"\n      ❌ Retry error on {sym}: {e}")
                time.sleep(0.05)

            if retry_dfs or retry_logs or retry_deletes:
                flush_batches(bq_client, retry_dfs, retry_logs, retry_deletes)
            print(f"   ✅ Retry complete: recovered {recovered}/{len(lagging)} lagging symbols.")

        up_to_date_cnt = sum(1 for dt in seen_dates.values() if dt >= target_date)
        print(f"   📊 Latest market date: {target_date} | Synced: {up_to_date_cnt}/{len(symbols_to_fetch)} symbols")

    print("\n--- 🎉 Database Technicals Update Complete ---")
    if len(failed_symbols) > max(10, int(0.10 * len(symbols_to_fetch))):
        raise RuntimeError(f"Technical price refresh failed for {len(failed_symbols)}/{len(symbols_to_fetch)} symbols")

if __name__ == "__main__":
    main()
