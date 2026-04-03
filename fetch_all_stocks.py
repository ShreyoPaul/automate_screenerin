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

# ── Header parser ──────────────────────────────────────────────────────────────
def parse_headers(header_cells: list[str]):
    """
    Clean raw header text from the screener table.
    Skips the first cell (serial number column).
    Inserts 'Symbol' right after 'Name'.
    """

    # Drop serial-number header (index 0)
    headers = header_cells[1:]

    headers.insert(1, "Symbol")
    return headers


# ── Main scraper ───────────────────────────────────────────────────────────────
async def fetch_all_stocks() -> pd.DataFrame:
    load_dotenv()

    screener_email    = os.getenv("SCREENER_EMAIL")
    screener_password = os.getenv("SCREENER_PASSWORD")
    screener_query    = os.getenv("SCREENER_QUERY")

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=False)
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
                time.sleep(2 * 60)
                await page.goto("https://www.screener.in/login/?next=/screen/new/")
                await page.wait_for_selector('input[name="username"]')
                await page.fill('input[name="username"]', screener_email)
                await page.fill('input[name="password"]', screener_password)
                await page.click('button[type="submit"]')
                logger.info("Logged in to screener.in")

                login_button = page.get_by_text("Welcome back!")

            else:
                # Not found - do something else
                print("Already logged in")

        # await page.get_by_role("link", name="Login here", exact=True).click()

        # ── Navigate to screen ─────────────────────────────────────────────────
        await page.get_by_role("link", name="Screens", exact=True).click()
        await page.get_by_role("link", name="Create new screen", exact=True).click()

        await page.fill('textarea[name="query"]', screener_query)
        await page.locator(
            'xpath=/html/body/main/div[2]/form/div[3]/button[1]'
        ).click()

        await page.wait_for_selector("table.data-table")
        logger.info("Results table loaded")

        # ── Extract Symbols ────────────────────────────────────────────────────

        rows = await page.locator("xpath=/html/body/main/div[2]/div[4]/table/tbody/tr").all()

        company_symbol = []

        for row in rows:
            link_locator = row.locator("xpath=./td[2]/a")
            if await link_locator.count() > 0:
                url = await link_locator.get_attribute("href")
                ticker = url.split('/')[2]
                company_symbol.append(ticker)


        # ── Extract headers ────────────────────────────────────────────────────
        raw_headers = await page.locator(
            "table.data-table tbody tr th"
        ).all_inner_texts()

        columns = parse_headers(raw_headers)
        

        # ── Extract rows ───────────────────────────────────────────────────────
        rows = await page.locator("xpath=/html/body/main/div[2]/div[4]/table/tbody/tr").all()
        records = []

        idx_symbol = 0
        for _, row in enumerate(rows):
            cells = await row.locator("td").all_inner_texts()
            # Drop serial-number (first cell)
            cells = cells[1:]
            if not cells:
               continue

            # Insert symbol right after the company name (index 0)
            if(len(cells) < 1):
                continue
            else:
                cells.insert(1, company_symbol[idx_symbol])

                records.append(cells)

                idx_symbol = idx_symbol + 1

        await browser.close()

    df = pd.DataFrame(records, columns=columns[: len(records[0])])
    
    logger.info(f"Scraped {len(df)} rows  |  columns: {len(columns)} columns")
    return df


# ── DB helpers ─────────────────────────────────────────────────────────────────
def _ensure_table(engine, schema: str, df: pd.DataFrame):
    """Create the stocks table if it doesn't exist."""
    # Build dynamic column definitions for every column beyond Name & Symbol
    extra_cols = [c.lower()
        .replace(" ", "_")
        .replace("%", "pct")
        .replace("/", "_")
        .replace(".", "")   
        .replace("-", "_")
        .strip("_") for c in df.columns if c.lower() not in ("name", "symbol")]
    extra_ddl = "\n".join(
        f'    "{_col_name(col)}" FLOAT,' for col in extra_cols  
    )

    ddl = f"""
        CREATE TABLE IF NOT EXISTS {schema}.stocks (
            id          SERIAL PRIMARY KEY,
            name        TEXT NOT NULL,
            symbol      VARCHAR(20) NOT NULL,
            {extra_ddl}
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
        INSERT INTO {schema}.stocks ({col_list})
        VALUES ({param_list})
        ON CONFLICT DO NOTHING;
    """)

    records = [
        {_col_name(k): v for k, v in row.items()}
        for row in batch_df.to_dict(orient="records")
    ]

    stmt2 = text(f"""WITH latest_stock AS (
    SELECT DISTINCT ON (symbol)
        id,
        symbol,
        cmp_rs,
        scraped_at
    FROM screener_stocks.stocks
    ORDER BY symbol, scraped_at DESC
        )
        , periods AS (
            SELECT * FROM (VALUES
                ('1w', INTERVAL '7 days'),
                ('1m', INTERVAL '30 days'),
                ('6m', INTERVAL '180 days'),
                ('1y', INTERVAL '365 days'),
                ('2y', INTERVAL '730 days')
            ) AS t(period, duration)
        )

        INSERT INTO screener_stocks.performance_jobs (
            stock_id,
            symbol,
            baseline_price,
            baseline_date,
            period,
            target_date
        )
        SELECT
            ls.id,
            ls.symbol,
            ls.cmp_rs,
            ls.scraped_at,
            p.period,
            ls.scraped_at + p.duration
        FROM latest_stock ls
        CROSS JOIN periods p
        ON CONFLICT (stock_id, baseline_date, period) DO NOTHING;""")

    try:
        with engine.connect() as conn:
            conn.execute(stmt, records)
            conn.commit()
            conn.execute(stmt2)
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


# ── Entry point ────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    
    df = asyncio.run(fetch_all_stocks())

    # Quick preview
    print(df.head(10))

    # Persist to Supabase
    store_in_database(df)

    # Also save a local CSV as backup
    # df.to_csv("stocks.csv", index=False)
    # logger.info("Saved stocks.csv")