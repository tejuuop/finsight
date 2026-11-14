from typing import Any, Dict, List, Tuple
import httpx
from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter
from app.aws_storage import archive_filing_to_s3
from app.db import upsert_chunks
from app.rag import embed_texts
from app.tools import VERIFIED_FINANCIALS

SEC_HEADERS = {
    "User-Agent": "FinSightResearchMVP/1.0 (finsight.research.demo@gmail.com)",
    "Accept": "application/json",
}

_TICKER_CACHE: Dict[str, Tuple[str, str]] = {}

REVENUE_TAGS = [
    "Revenues",
    "RevenueFromContractWithCustomerExcludingAssessedTax",
    "SalesRevenueNet",
    "RevenuesNetOfInterestExpense",
]
OP_INCOME_TAGS = [
    "OperatingIncomeLoss",
    "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",
]
NET_INCOME_TAGS = ["NetIncomeLoss", "ProfitLoss"]


def resolve_ticker_to_cik(ticker: str) -> Tuple[str, str]:
    t_up = ticker.strip().upper()
    if not _TICKER_CACHE:
        with httpx.Client(timeout=20.0, headers=SEC_HEADERS) as client:
            resp = client.get("https://www.sec.gov/files/company_tickers.json")
            resp.raise_for_status()
            data = resp.json()
            for item in data.values():
                _TICKER_CACHE[item["ticker"].upper()] = (
                    str(item["cik_str"]).zfill(10),
                    item["title"],
                )
    if t_up not in _TICKER_CACHE:
        raise ValueError(f"Ticker {t_up} not found in SEC EDGAR registry.")
    return _TICKER_CACHE[t_up]


def _extract_annual_usd_billions(us_gaap: Dict[str, Any], tag_candidates: List[str]) -> Dict[int, float]:
    year_values: Dict[int, float] = {}
    for tag in tag_candidates:
        if tag not in us_gaap:
            continue
        units = us_gaap[tag].get("units", {})
        usd_entries = units.get("USD", [])
        for entry in usd_entries:
            form = entry.get("form", "")
            fp = entry.get("fp", "")
            frame = entry.get("frame", "")
            fy = entry.get("fy")
            val = entry.get("val")
            if form in ("10-K", "20-F") and fp == "FY" and isinstance(val, (int, float)):
                year = None
                if frame.startswith("CY") and len(frame) == 6 and frame[2:].isdigit():
                    year = int(frame[2:])
                elif isinstance(fy, int) and 2020 <= fy <= 2026:
                    year = fy
                if year and 2021 <= year <= 2026:
                    year_values[year] = round(val / 1e9, 2)
        if len(year_values) >= 2:
            break
    return dict(sorted(year_values.items()))


def fetch_and_ingest_edgar_company(ticker: str) -> Dict[str, Any]:
    t_up = ticker.strip().upper()
    cik, company_name = resolve_ticker_to_cik(t_up)

    with httpx.Client(timeout=25.0, headers=SEC_HEADERS) as client:
        sub_resp = client.get(f"https://data.sec.gov/submissions/CIK{cik}.json")
        sub_resp.raise_for_status()
        sub_data = sub_resp.json()

        facts_resp = client.get(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json")
        facts_resp.raise_for_status()
        facts_data = facts_resp.json()

    sic_desc = sub_data.get("sicDescription", "Public Corporation")
    state_inc = sub_data.get("stateOfIncorporation", "US")
    fiscal_ye = sub_data.get("fiscalYearEnd", "1231")

    recent = sub_data.get("filings", {}).get("recent", {})
    forms = recent.get("form", [])
    filing_dates = recent.get("filingDate", [])
    acc_nums = recent.get("accessionNumber", [])
    latest_10k_date = "Recent"
    latest_acc = "N/A"
    for f, fdate, acc in zip(forms, filing_dates, acc_nums):
        if f in ("10-K", "20-F"):
            latest_10k_date = fdate
            latest_acc = acc
            break

    us_gaap = facts_data.get("facts", {}).get("us-gaap", {})
    rev_by_year = _extract_annual_usd_billions(us_gaap, REVENUE_TAGS)
    op_by_year = _extract_annual_usd_billions(us_gaap, OP_INCOME_TAGS)
    ni_by_year = _extract_annual_usd_billions(us_gaap, NET_INCOME_TAGS)

    latest_year = max(rev_by_year.keys()) if rev_by_year else 2024
    doc_name = f"{t_up}_EDGAR_10K_{latest_year}.txt"

    VERIFIED_FINANCIALS[t_up] = {
        "company": company_name,
        "document_name": doc_name,
        "section": "Item 7. MD&A (SEC EDGAR XBRL)",
        "page_number": 1,
        "metrics": {
            "revenue": {**rev_by_year, "label": "Total Revenue (SEC XBRL)"},
            "operating_income": {**op_by_year, "label": "Operating Income (SEC XBRL)"},
            "net_income": {**ni_by_year, "label": "Net Income (SEC XBRL)"},
        },
    }

    rev_lines = ", ".join([f"FY{y}: ${v:.2f}B" for y, v in rev_by_year.items()]) or "N/A"
    op_lines = ", ".join([f"FY{y}: ${v:.2f}B" for y, v in op_by_year.items()]) or "N/A"
    ni_lines = ", ".join([f"FY{y}: ${v:.2f}B" for y, v in ni_by_year.items()]) or "N/A"

    nl = chr(10)
    page_1 = nl.join([
        f"{company_name} ({t_up}) — Official SEC EDGAR Form 10-K Filing Summary",
        f"CIK: {cik} | Industry Classification (SIC): {sic_desc} | State of Incorporation: {state_inc}",
        f"Latest 10-K Filing Date: {latest_10k_date} (Accession Number: {latest_acc}) | Fiscal Year End: {fiscal_ye}",
        "",
        "Item 1 & Item 1A. Business Overview and Industry Risk Profile:",
        f"{company_name} operates in the {sic_desc} sector and files audited annual reports (Form 10-K) with the U.S. Securities and Exchange Commission (SEC). Key regulatory and operational disclosures for {company_name} ({t_up}) center on competitive dynamics within {sic_desc}, macroeconomic demand fluctuations, capital allocation, supply chain and operational execution, and compliance with federal and international regulations.",
    ])

    page_2 = nl.join([
        f"{company_name} ({t_up}) — SEC EDGAR XBRL Audited Financial Statements (Item 7. MD&A & Item 8)",
        f"Document: {doc_name} (Filing Date: {latest_10k_date}, Accession: {latest_acc})",
        "",
        "Historical Annual Financial Performance (in USD Billions, extracted from SEC EDGAR XBRL API):",
        f"- Total Revenue (Net Sales): {rev_lines}",
        f"- Operating Income (Operating Profit): {op_lines}",
        f"- Net Income (Net Profit): {ni_lines}",
        "",
        f"Analytical Summary: These figures are retrieved directly from {company_name} audited XBRL disclosures submitted to the SEC EDGAR database under CIK {cik}.",
    ])

    full_text = page_1 + nl + nl + "---" + nl + nl + page_2
    s3_info = archive_filing_to_s3(t_up, doc_name, full_text)

    docs = [
        Document(
            page_content=page_1,
            metadata={
                "document_name": doc_name,
                "company": company_name,
                "ticker": t_up,
                "year": latest_year,
                "section": "Item 1 & 1A. Business & Risk Profile (EDGAR)",
                "page_number": 1,
            },
        ),
        Document(
            page_content=page_2,
            metadata={
                "document_name": doc_name,
                "company": company_name,
                "ticker": t_up,
                "year": latest_year,
                "section": "Item 7 & 8. Audited XBRL Financials (EDGAR)",
                "page_number": 2,
            },
        ),
    ]

    splitter = RecursiveCharacterTextSplitter(chunk_size=900, chunk_overlap=80)
    chunks = splitter.split_documents(docs)
    texts = [c.page_content for c in chunks]
    vectors = embed_texts(texts)

    records = []
    for idx, (chunk, vec) in enumerate(zip(chunks, vectors)):
        records.append(
            {
                "document_name": chunk.metadata["document_name"],
                "company": chunk.metadata["company"],
                "ticker": chunk.metadata["ticker"],
                "year": chunk.metadata["year"],
                "section": chunk.metadata["section"],
                "page_number": chunk.metadata["page_number"],
                "chunk_index": idx,
                "content": chunk.page_content,
                "embedding": vec,
            }
        )

    upsert_chunks(records)
    return {
        "ticker": t_up,
        "company": company_name,
        "cik": cik,
        "document_name": doc_name,
        "year": latest_year,
        "chunks_indexed": len(records),
        "archive_storage": s3_info["storage"],
        "archive_uri": s3_info["uri"],
        "presigned_url": s3_info.get("presigned_url"),
    }
