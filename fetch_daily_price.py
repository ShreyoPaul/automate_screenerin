import asyncio
import os
import concurrent.futures
import time

import pandas as pd
from dotenv import load_dotenv
from playwright.async_api import async_playwright

from utils.init_db import init_db
from utils.logger import logger
from sqlalchemy import text
from sqlalchemy import Engine

# ── Main scraper ───────────────────────────────────────────────────────────────
async def fetch_all_stocks(rows) -> pd.DataFrame:
    load_dotenv()

    screener_email    = os.getenv("SCREENER_EMAIL")
    screener_password = os.getenv("SCREENER_PASSWORD")

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        page    = await browser.new_page()

        # ── Login ──────────────────────────────────────────────────────────────
        await page.goto("https://www.screener.in/login/?next=/screen/new/")
        await page.wait_for_selector('input[name="username"]')
        await page.fill('input[name="username"]', screener_email)
        await page.fill('input[name="password"]', screener_password)
        await page.click('button[type="submit"]')
        logger.info("Logged in to screener.in")

        login_button = page.get_by_text("Welcome back!")
        while await login_button.is_visible():
            if await login_button.is_visible():
                await asyncio.sleep(2 * 60)
                await page.goto("https://www.screener.in/login/?next=/screen/new/")
                await page.wait_for_selector('input[name="username"]')
                await page.fill('input[name="username"]', screener_email)
                await page.fill('input[name="password"]', screener_password)
                await page.click('button[type="submit"]')
                logger.info("Logged in to screener.in")
                login_button = page.get_by_text("Welcome back!")
            else:
                print("Already logged in")

        # ── Visit each symbol ──────────────────────────────────────────────────
        records = []

        MAX_RETRIES    = 4
        RETRY_WAIT_SEC = 60 * MAX_RETRIES# seconds

        for row in rows:
            symbol  = row["symbol"]
            stock_id = row["id"]
            url     = f"https://www.screener.in/company/{symbol}/"
            price   = None
            success = False

            for attempt in range(1, MAX_RETRIES + 1):
                try:
                    await page.goto(url)
                    await page.wait_for_load_state("networkidle")

                    # ── Check for rate-limit / error page ─────────────────────
                    if "too many requests" in (await page.title()).lower() or \
                       "429" in page.url or \
                       "rate limit" in (await page.content()).lower():
                        raise Exception("Rate limited by screener")

                    # ── Extract price ──────────────────────────────────────────
                    price_locator = page.locator("xpath=//*[@id='top']/div[1]/div/div[2]/div[1]/span[1]")
                    await price_locator.wait_for(timeout=5000)
                    price   = await price_locator.inner_html()
                    price   = float(price.replace("₹", "").replace(",", "").strip())
                    success = True
                    await asyncio.sleep(0.7)
                    break  # success — exit retry loop

                except Exception as e:
                    logger.warning(f"Attempt {attempt}/{MAX_RETRIES} failed for {symbol}: {e}")

                    if attempt < MAX_RETRIES:
                        logger.info(f"Retrying {symbol} in {RETRY_WAIT_SEC/60} minutes...")
                        await asyncio.sleep(RETRY_WAIT_SEC)
                    else:
                        logger.error(f"All {MAX_RETRIES} attempts failed for {symbol}. Skipping.")

            records.append({"stock_id": stock_id, "symbol": symbol, "price": price if success else None})
            logger.info(f"Symbol: {symbol} | Price: {price}")

        await browser.close()

    df = pd.DataFrame(records, columns=["stock_id","symbol", "price"])
    logger.info(f"Fetched prices for {len(df)} symbols")
    return df     

def _ensure_table(engine, schema: str, df: pd.DataFrame):
    """Create the stocks table if it doesn't exist."""
    extra_cols = [c.lower()
        .replace(" ", "_")
        .replace("%", "pct")
        .replace("/", "_")
        .replace(".", "")
        .replace("-", "_")
        .strip("_") for c in df.columns if c.lower() not in ("name", "symbol")]

    ddl = f"""
        CREATE TABLE IF NOT EXISTS {schema}.daily_stocks (
            id          SERIAL PRIMARY KEY,
            stock_id    INT REFERENCES {schema}.stocks(id),
            symbol      VARCHAR(20) NOT NULL,
            price       FLOAT,
            scraped_at  TIMESTAMPTZ DEFAULT NOW()
        );
    """
    
    with engine.connect() as conn:
        conn.execute(text(ddl))
        conn.commit()
    logger.info(f"Table {schema}.stocks verified / created")

def _col_name(label: str) -> str:
    """Convert a DataFrame column header to a safe SQL identifier."""
    return (
        label.lower()
        .replace(" ", "_")
        .replace("%", "pct")
        .replace("/", "_")
        .replace(".", "")   
        .replace("-", "_")
        .strip("_")
    )

def _insert_batch(engine: Engine, schema: str, batch_df: pd.DataFrame):
    """Insert one batch (a slice of the DataFrame) into the DB."""
    cols      = [_col_name(c) for c in batch_df.columns]
    col_list  = ", ".join(f'"{c}"' for c in cols)
    param_list = ", ".join(f":{c}" for c in cols)

    stmt = text(f"""
        INSERT INTO {schema}.daily_stocks ({col_list})
        VALUES ({param_list})
        ON CONFLICT DO NOTHING;
    """)

    records = [
        {_col_name(k): v for k, v in row.items()}
        for row in batch_df.to_dict(orient="records")
    ]

    try:
        with engine.connect() as conn:
            conn.execute(stmt, records)
            conn.commit()
        logger.info(f"Inserted batch of {len(batch_df)} rows")
    except Exception as exc:
        logger.error(f"Batch insert error: {exc}⚠️")
        raise

def store_in_database(df: pd.DataFrame):
    engine, schema = init_db()
    _ensure_table(engine, schema, df)

    batch_size = 100
    chunks = [df.iloc[i : i + batch_size] for i in range(0, len(df), batch_size)]
    logger.info(f"{len(df)} rows → {len(chunks)} batches of {batch_size}")

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as executor:
        futures = [
            executor.submit(_insert_batch, engine, schema, chunk)
            for chunk in chunks
        ]
        for fut in futures:
            fut.result()           # re-raises exceptions from worker threads

    logger.info("All batches inserted successfully")

def fetch_from_DB():
    engine, schema = init_db()

    stmt = text(f"""SELECT id, symbol FROM {schema}.stocks""")

    with engine.connect() as conn:
        result = conn.execute(stmt)
        rows = [{"id": row[0], "symbol": row[1]} for row in result.fetchall()]

    return rows

if __name__ == "__main__":

    rows = fetch_from_DB()

    print(rows)
    
    df = asyncio.run(fetch_all_stocks(rows))

    # Quick preview
    print(df.head(10))

    # Persist to Supabase
    store_in_database(df)