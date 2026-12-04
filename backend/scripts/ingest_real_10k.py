import re
import time
from html.parser import HTMLParser
from typing import Any, Dict, List, Tuple

import httpx
from langchain_text_splitters import RecursiveCharacterTextSplitter

from app.db import get_connection
from app.rag import embed_texts

TICKERS = ["AAPL", "MSFT", "NVDA"]

SEC_HEADERS = {
    "User-Agent": "FinSightResearchMVP/1.0 (ambernfc@gmail.com)",
    "Accept-Encoding": "gzip, deflate",
}

SKIP_TAGS = {
    "head", "script", "style", "noscript", "svg",
    "ix:header", "ix:hidden", "ix:resources", "ix:references",
}
BLOCK_TAGS = {
    "p", "div", "tr", "li", "h1", "h2", "h3", "h4", "h5", "h6",
    "br", "hr", "section", "article", "table",
}
CELL_TAGS = {"td", "th"}
VOID_TAGS = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source"}

ITEM_HEADER_RE = re.compile(
    r"^(ITEM\s+(?:1A|1B|1C|1|2|3|4|5|6|7A|7|8|9A|9B|9|10|11|12|13|14|15)\.?\s*[^\n]{0,90})$",
    re.IGNORECASE,
)


class SECHTMLTextExtractor(HTMLParser):
    """Strip HTML and hidden Inline-XBRL blocks while preserving paragraph/table breaks."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: List[str] = []
        self.skip_stack: List[str] = []

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Any]]) -> None:
        t = tag.lower()
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        style = attr_map.get("style", "").replace(" ", "").lower()
        is_hidden = t in SKIP_TAGS or ("display:none" in style and t not in VOID_TAGS)

        if is_hidden and t not in VOID_TAGS:
            self.skip_stack.append(t)
            return
        if self.skip_stack:
            return
        if t in BLOCK_TAGS:
            self.parts.append("\n")
        elif t in CELL_TAGS:
            self.parts.append(" | ")

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if self.skip_stack:
            if t in self.skip_stack:
                while self.skip_stack and self.skip_stack.pop() != t:
                    pass
            return
        if t in BLOCK_TAGS:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self.skip_stack:
            self.parts.append(data)

    def get_clean_lines(self) -> List[str]:
        raw = "".join(self.parts).replace("\xa0", " ").replace("\u200b", "")
        clean_lines: List[str] = []
        for line in raw.splitlines():
            # Clean redundant spaces and empty table pipes
            line = re.sub(r"[ \t]+", " ", line).strip()
            line = re.sub(r"^(\|\s*)+|(\s*\|)+$", "", line).strip()
            line = re.sub(r"(\s*\|\s*){2,}", " | ", line).strip()
            if len(line) < 3:
                continue
            clean_lines.append(line)
        return clean_lines


def resolve_ticker_map(client: httpx.Client) -> Dict[str, Tuple[str, str]]:
    resp = client.get("https://www.sec.gov/files/company_tickers.json")
    resp.raise_for_status()
    mapping: Dict[str, Tuple[str, str]] = {}
    for item in resp.json().values():
        mapping[item["ticker"].upper()] = (str(item["cik_str"]).zfill(10), item["title"])
    return mapping


def fetch_latest_10k_html(client: httpx.Client, cik: str) -> Dict[str, Any]:
    sub_resp = client.get(f"https://data.sec.gov/submissions/CIK{cik}.json")
    sub_resp.raise_for_status()
    recent = sub_resp.json().get("filings", {}).get("recent", {})

    forms = recent.get("form", [])
    acc_nums = recent.get("accessionNumber", [])
    primary_docs = recent.get("primaryDocument", [])
    filing_dates = recent.get("filingDate", [])
    report_dates = recent.get("reportDate", [])

    for form, acc, doc, fdate, rdate in zip(forms, acc_nums, primary_docs, filing_dates, report_dates):
        if form == "10-K":
            acc_clean = acc.replace("-", "")
            url = f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{acc_clean}/{doc}"
            print(f"  Downloading official 10-K ({fdate}): {url}")
            html_resp = client.get(url)
            html_resp.raise_for_status()
            year = int((rdate or fdate)[:4])
            return {
                "html": html_resp.text,
                "filing_date": fdate,
                "year": year,
                "primary_doc": doc,
                "url": url,
            }
    raise RuntimeError(f"No 10-K found for CIK {cik}")


def build_sectioned_chunks(
    lines: List[str],
    ticker: str,
    company: str,
    year: int,
    doc_name: str,
) -> List[Dict[str, Any]]:
    """Group cleaned 10-K lines by Item section, estimate page numbers, and split into chunks."""
    sections: List[Tuple[str, int, str]] = []
    current_section = "Form 10-K Overview"
    buffer: List[str] = []
    char_offset = 0
    section_start_char = 0

    for line in lines:
        # Ignore Table of Contents lines (ending with page numbers or dotted leaders)
        is_toc_line = bool(re.search(r"(\.{3,}|\s\d{1,3})$", line))
        match = ITEM_HEADER_RE.match(line)
        if match and not is_toc_line and len(line) <= 100:
            if buffer:
                sections.append((current_section, section_start_char, "\n".join(buffer)))
                buffer = []
            current_section = re.sub(r"\s+", " ", match.group(1)).strip()
            section_start_char = char_offset
        else:
            buffer.append(line)
        char_offset += len(line) + 1

    if buffer:
        sections.append((current_section, section_start_char, "\n".join(buffer)))

    splitter = RecursiveCharacterTextSplitter(
        chunk_size=1200,
        chunk_overlap=150,
        separators=["\n\n", "\n", ". ", " ", ""],
    )

    records: List[Dict[str, Any]] = []
    chunk_idx = 0
    for sec_name, start_char, text in sections:
        if len(text) < 120:
            continue
        pieces = splitter.split_text(text)
        running_char = start_char
        for piece in pieces:
            # Skip tiny or pure-symbol chunks
            non_space = re.sub(r"\s+", "", piece)
            alpha_ratio = sum(ch.isalpha() for ch in non_space) / max(len(non_space), 1)
            if len(piece) < 120 or alpha_ratio < 0.25:
                running_char += len(piece)
                continue

            est_page = max(1, (running_char // 3200) + 1)
            records.append(
                {
                    "document_name": doc_name,
                    "company": company,
                    "ticker": ticker,
                    "year": year,
                    "section": sec_name[:100],
                    "page_number": est_page,
                    "chunk_index": chunk_idx,
                    "content": piece,
                }
            )
            chunk_idx += 1
            running_char += len(piece)
    return records


def replace_ticker_in_db(ticker: str, records: List[Dict[str, Any]], batch_size: int = 50) -> None:
    """Replace old chunks for a ticker with real 10-K chunks using fast batched inserts."""
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM document_chunks WHERE ticker = %s;", (ticker,))
            for i in range(0, len(records), batch_size):
                batch = records[i : i + batch_size]
                placeholders = ", ".join(
                    ["(%s, %s, %s, %s, %s, %s, %s, %s, %s::vector)"] * len(batch)
                )
                values: List[Any] = []
                for r in batch:
                    values.extend(
                        [
                            r["document_name"],
                            r["company"],
                            r["ticker"],
                            r["year"],
                            r["section"],
                            r["page_number"],
                            r["chunk_index"],
                            r["content"],
                            str(r["embedding"]),
                        ]
                    )
                cur.execute(
                    f"""
                    INSERT INTO document_chunks (
                        document_name, company, ticker, year, section,
                        page_number, chunk_index, content, embedding
                    ) VALUES {placeholders}
                    ON CONFLICT (document_name, chunk_index) DO UPDATE SET
                        section = EXCLUDED.section,
                        page_number = EXCLUDED.page_number,
                        content = EXCLUDED.content,
                        embedding = EXCLUDED.embedding;
                    """,
                    values,
                )
        conn.commit()


def main() -> None:
    with httpx.Client(timeout=45.0, headers=SEC_HEADERS, follow_redirects=True) as client:
        print("Resolving tickers from SEC EDGAR...")
        ticker_map = resolve_ticker_map(client)

        for ticker in TICKERS:
            t0 = time.time()
            cik, company = ticker_map[ticker]
            print(f"\n=== {ticker} ({company}, CIK {cik}) ===")

            filing = fetch_latest_10k_html(client, cik)
            doc_name = f"{ticker}_10K_{filing['year']}_SEC.htm"

            extractor = SECHTMLTextExtractor()
            extractor.feed(filing["html"])
            lines = extractor.get_clean_lines()
            print(f"  Extracted {len(lines)} clean lines from official 10-K HTML")

            records = build_sectioned_chunks(lines, ticker, company, filing["year"], doc_name)
            print(f"  Created {len(records)} chunks. Generating 384-dim embeddings locally...")

            texts = [r["content"] for r in records]
            vectors = embed_texts(texts)
            for rec, vec in zip(records, vectors):
                rec["embedding"] = vec

            print(f"  Uploading {len(records)} chunks to Supabase pgvector...")
            replace_ticker_in_db(ticker, records)
            print(f"  Done with {ticker} in {time.time() - t0:.1f}s ({len(records)} real chunks indexed)")
            time.sleep(0.5)  # Respect SEC EDGAR rate limits


if __name__ == "__main__":
    main()