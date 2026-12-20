import os
import pandas as pd
import requests
from curl_cffi import requests as browser_requests
import zipfile
import io
import datetime
import time
from dotenv import load_dotenv

# 1. Load environment variables
load_dotenv()

GCP_PROJECT_ID = "adk-mini-project"
BQ_DATASET_TABLE = "stocks.all_listed_stocks"

if not GCP_PROJECT_ID or not BQ_DATASET_TABLE:
    raise ValueError("Missing GCP project or table details in .env file.")

def fetch_nse_data():
    """Fetches and cleans pure NSE stock data."""
    urls = [
        "https://archives.nseindia.com/content/equities/EQUITY_L.csv",
        "https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv",
    ]
    headers = {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)',
        'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8'
    }
    
    for url in urls:
        for client_name in ("standard", "browser"):
          for attempt in range(2):
            try:
                print(f"Fetching master list from NSE ({url}, {client_name}, attempt {attempt + 1}/2)...")
                if client_name == "browser":
                    response = browser_requests.get(url, headers=headers, timeout=15, impersonate="chrome")
                else:
                    response = requests.get(url, headers=headers, timeout=15)
                response.raise_for_status()
                df = pd.read_csv(io.StringIO(response.text))
                df.columns = df.columns.str.strip()

                nse_df = df[['SYMBOL', 'NAME OF COMPANY', 'ISIN NUMBER', 'DATE OF LISTING']].copy()
                nse_df = nse_df.rename(columns={
                    'SYMBOL': 'nse_symbol',
                    'NAME OF COMPANY': 'company_name',
                    'ISIN NUMBER': 'isin',
                    'DATE OF LISTING': 'listing_date'
                })

                nse_df = nse_df[nse_df['isin'].astype(str).str.startswith(('INE', 'IN9'))]
                nse_df['listing_date'] = pd.to_datetime(nse_df['listing_date'], format='%d-%b-%Y', errors='coerce').dt.date
                nse_df['is_on_nse'] = True
                if len(nse_df) < 1000:
                    raise ValueError(f"NSE list unexpectedly small: {len(nse_df)} rows")
                return nse_df
            except Exception as e:
                print(f"Warning: NSE fetch failed: {e}")
                if attempt < 1:
                    time.sleep(2 ** attempt)
    print('NSE equity-list CSV unavailable; trying the official UDiFF daily bhavcopy.')
    return fetch_nse_udiff_data()

def fetch_nse_udiff_data():
    """Recover symbol, name and ISIN from the official NSE daily cash-market file."""
    series_priority = {'EQ': 0, 'BE': 1, 'BZ': 2, 'SM': 3, 'ST': 4}
    for days_back in range(7):
        trading_day = datetime.datetime.now() - datetime.timedelta(days=days_back)
        url = ("https://archives.nseindia.com/content/cm/"
               f"BhavCopy_NSE_CM_0_0_0_{trading_day:%Y%m%d}_F_0000.csv.zip")
        try:
            response = requests.get(url, timeout=15)
            if response.status_code != 200:
                continue
            with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
                csv_name = next((name for name in archive.namelist() if name.lower().endswith('.csv')), None)
                if csv_name is None:
                    continue
                df = pd.read_csv(archive.open(csv_name), low_memory=False)
            required = {'TckrSymb', 'SctySrs', 'ISIN', 'FinInstrmNm'}
            if not required.issubset(df.columns):
                raise ValueError(f'UDiFF columns missing: {required - set(df.columns)}')
            df = df[df['SctySrs'].isin(series_priority)].copy()
            df = df[df['ISIN'].astype(str).str.startswith(('INE', 'IN9'))]
            df['series_priority'] = df['SctySrs'].map(series_priority)
            df = df.sort_values('series_priority').drop_duplicates('TckrSymb')
            nse_df = df[['TckrSymb', 'FinInstrmNm', 'ISIN']].rename(columns={
                'TckrSymb': 'nse_symbol', 'FinInstrmNm': 'company_name', 'ISIN': 'isin'})
            nse_df['nse_symbol'] = nse_df['nse_symbol'].astype(str).str.strip()
            nse_df['company_name'] = nse_df['company_name'].astype(str).str.strip()
            nse_df['listing_date'] = pd.NaT
            nse_df['is_on_nse'] = True
            if len(nse_df) < 1000:
                raise ValueError(f'UDiFF equity universe unexpectedly small: {len(nse_df)}')
            nse_df.attrs['source'] = 'udiff'
            print(f'-> Recovered {len(nse_df)} NSE symbols from UDiFF {trading_day:%Y-%m-%d}')
            return nse_df
        except Exception as error:
            print(f'Warning: UDiFF fetch failed for {trading_day:%Y-%m-%d}: {error}')
    return pd.DataFrame()

def fetch_bse_data():
    """Fetches and cleans pure BSE stock data."""
    url = "https://api.bseindia.com/BseIndiaAPI/api/ListofScripData/w?Group=&Scripcode=&industry=&segment=Equity&status=Active"
    bse_headers = {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)',
        'Accept': 'application/json, text/plain, */*',
        'Origin': 'https://www.bseindia.com',
        'Referer': 'https://www.bseindia.com/',
        'Sec-Fetch-Mode': 'cors',
        'Sec-Fetch-Site': 'same-site'
    }
    
    try:
        print("Fetching master list from BSE...")
        try:
            response = requests.get(url, headers=bse_headers, timeout=15)
            response.raise_for_status()
        except requests.RequestException:
            response = browser_requests.get(url, headers=bse_headers, timeout=20, impersonate="chrome")
            response.raise_for_status()
        
        bse_json = response.json()
        if not bse_json:
             return pd.DataFrame()
             
        df = pd.DataFrame(bse_json)
        df.columns = df.columns.str.lower()
        
        if not {'scrip_cd', 'scrip_name', 'isin_number'}.issubset(df.columns):
            return pd.DataFrame()

        bse_df = df.copy()
        if 'group' in bse_df.columns:
            invalid_groups = ['E', 'G', 'F', 'FC', 'IF', 'IT', 'MF']
            bse_df = bse_df[~bse_df['group'].isin(invalid_groups)]
            
        bse_df = bse_df.rename(columns={
            'scrip_cd': 'bse_symbol',
            'scrip_name': 'company_name_bse',
            'isin_number': 'isin'
        })
        
        bse_df = bse_df[bse_df['isin'].astype(str).str.startswith(('INE', 'IN9'))]
        bse_df = bse_df[['bse_symbol', 'company_name_bse', 'isin']].copy()
        bse_df = bse_df.drop_duplicates(subset=['isin'])
        if len(bse_df) < 500:
            raise ValueError(f"BSE list unexpectedly small: {len(bse_df)} rows")
        bse_df['is_on_bse'] = True
        return bse_df
        
    except Exception as e:
        print(f"Warning: Failed to fetch BSE data. Error: {e}")
        return pd.DataFrame()

def fetch_official_nse_market_cap():
    """
    Downloads the PR Zip file from NSE for the most recent trading day,
    extracts the MCAP file, and returns a DataFrame of Symbol and Market Cap.
    """
    print("Searching for the most recent official NSE PR archive...")
    headers = {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)',
        'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8'
    }
    
    # Loop back up to 5 days to handle weekends/holidays seamlessly
    for i in range(5):
        target_date = datetime.datetime.now() - datetime.timedelta(days=i)
        date_str_short = target_date.strftime("%d%m%y")
        
        zip_url = f"https://archives.nseindia.com/archives/equities/bhavcopy/pr/PR{date_str_short}.zip"
        
        try:
            response = requests.get(zip_url, headers=headers, timeout=10)
            if response.status_code in (401, 403):
                response = browser_requests.get(zip_url, headers=headers, timeout=15, impersonate="chrome")
            if response.status_code == 200:
                print(f"-> Successfully located PR file for {target_date.strftime('%d-%b-%Y')}")
                
                # Extract the zip entirely in memory
                with zipfile.ZipFile(io.BytesIO(response.content)) as z:
                    mcap_filename = next((name for name in z.namelist() if name.lower().startswith('mcap') and name.lower().endswith('.csv')), None)
                    
                    if not mcap_filename:
                        print("-> MCAP file not found in the zip. Trying previous day...")
                        continue
                        
                    print(f"-> Extracting internal file: {mcap_filename}")
                    
                    with z.open(mcap_filename) as f:
                        mcap_df = pd.read_csv(f)
                        mcap_df.columns = mcap_df.columns.str.strip().str.lower()
                        
                        # Dynamically find the market cap column to future-proof against NSE column renames
                        mcap_col = next((col for col in mcap_df.columns if 'market cap' in col or 'mcap' in col), None)
                        
                        if 'symbol' in mcap_df.columns and mcap_col:
                            mcap_df = mcap_df.rename(columns={'symbol': 'nse_symbol', mcap_col: 'market_cap_raw'})
                            # Convert raw INR to Crores (1 Crore = 10,000,000 INR)
                            mcap_df['market_cap_cr'] = mcap_df['market_cap_raw'] / 10000000
                            
                            # Keep only unique symbols (in case of multiple series like EQ, BE, etc.)
                            mcap_df = mcap_df.drop_duplicates(subset=['nse_symbol'])
                            return mcap_df[['nse_symbol', 'market_cap_cr']].copy()
                        else:
                            print("-> Warning: Expected columns not found in MCAP file.")
                            return pd.DataFrame()
            else:
                continue
                
        except Exception as e:
            print(f"Error checking {date_str_short}: {e}")
            continue
            
    print("Failed to find a valid PR Zip file in the last 5 days.")
    return pd.DataFrame()


def validate_master_size(current_count, previous_count):
    """Refuse to replace the master table after an implausible source drop."""
    minimum_count = max(500, int(previous_count * 0.8))
    if current_count < minimum_count:
        raise RuntimeError(
            f"Filtered stock list unexpectedly small ({current_count} < {minimum_count}); "
            "preserving existing table"
        )

# --- MAIN EXECUTION ---
if __name__ == "__main__":
    from google.api_core.exceptions import NotFound
    from google.cloud import bigquery

    nse_data = fetch_nse_data()
    bse_data = fetch_bse_data()

    if nse_data.empty:
        raise RuntimeError("NSE data fetching failed. Cannot perform left join without primary NSE data.")
    if nse_data.attrs.get('source') == 'udiff':
        # Daily bhavcopy does not carry the original listing date. Retain dates
        # from the existing master for known symbols instead of overwriting them.
        prior_client = bigquery.Client(project=GCP_PROJECT_ID)
        try:
            previous_dates = prior_client.query(f"""
                SELECT nse_symbol, listing_date
                FROM `{GCP_PROJECT_ID}.{BQ_DATASET_TABLE}`
            """).to_dataframe()
        except NotFound:
            previous_dates = pd.DataFrame(columns=['nse_symbol', 'listing_date'])
        nse_data = nse_data.merge(previous_dates, on='nse_symbol', how='left', suffixes=('', '_previous'))
        nse_data['listing_date'] = nse_data['listing_date'].combine_first(nse_data['listing_date_previous'])
        nse_data = nse_data.drop(columns=['listing_date_previous'])
    if bse_data.empty:
        print("BSE source unavailable; preserving the previous BSE mapping from BigQuery.")
        client = bigquery.Client(project=GCP_PROJECT_ID)
        try:
            bse_data = client.query(f"""
                SELECT isin, bse_symbol, is_on_bse
                FROM `{GCP_PROJECT_ID}.{BQ_DATASET_TABLE}`
                WHERE isin IS NOT NULL
            """).to_dataframe().drop_duplicates(subset=['isin'])
        except NotFound as e:
            raise RuntimeError("BSE unavailable and no previous master table exists") from e
        if bse_data.empty:
            raise RuntimeError("BSE unavailable and the previous BSE mapping is empty")

    print("\nMerging datasets on ISIN (Left Join on NSE)...")
    
    merged_df = pd.merge(nse_data, bse_data, on='isin', how='left')
    if 'company_name_bse' in merged_df.columns:
        merged_df = merged_df.drop(columns=['company_name_bse'])

    merged_df['is_on_nse'] = True 
    merged_df['is_on_bse'] = merged_df['is_on_bse'].fillna(False)
    
    print(f"Total NSE-focused stocks before filtering: {len(merged_df)}")

    # --- OFFICIAL MARKET CAP FILTERING ---
    market_cap_df = fetch_official_nse_market_cap()
    if market_cap_df.empty:
        raise RuntimeError("Market-cap source unavailable; preserving the existing stock master table")
    
    merged_df = pd.merge(merged_df, market_cap_df, on='nse_symbol', how='left')
    merged_df['market_cap_cr'] = merged_df['market_cap_cr'].fillna(0)

    # Apply the >= 1000 Cr Filter
    merged_df = merged_df[merged_df['market_cap_cr'] >= 1000].copy()
    print(f"Total stocks remaining AFTER applying >= 1000 Cr Market Cap filter: {len(merged_df)}")

    client = bigquery.Client(project=GCP_PROJECT_ID)
    try:
        previous_count = client.get_table(f"{GCP_PROJECT_ID}.{BQ_DATASET_TABLE}").num_rows
    except NotFound:
        previous_count = 0
    validate_master_size(len(merged_df), previous_count)

    # --- UPLOAD TO BIGQUERY ---
    print(f"\nPushing data to BigQuery table: {BQ_DATASET_TABLE}...")
    
    bq_schema = [
        {'name': 'nse_symbol', 'type': 'STRING'},
        {'name': 'company_name', 'type': 'STRING'},
        {'name': 'isin', 'type': 'STRING'},
        {'name': 'listing_date', 'type': 'DATE'},  
        {'name': 'bse_symbol', 'type': 'STRING'},
        {'name': 'is_on_nse', 'type': 'BOOLEAN'},
        {'name': 'is_on_bse', 'type': 'BOOLEAN'},
        {'name': 'market_cap_cr', 'type': 'FLOAT64'} 
    ]
    
    try:
        merged_df.to_gbq(
            destination_table=BQ_DATASET_TABLE,
            project_id=GCP_PROJECT_ID,
            if_exists='replace',
            table_schema=bq_schema
        )
        print("Success! The BigQuery table has been fully overridden with native Exchange Market Cap data.")
    except Exception as e:
        print(f"BigQuery upload failed: {e}")
        raise
