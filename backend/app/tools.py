from typing import Any, Dict, Optional

VERIFIED_FINANCIALS: Dict[str, Dict[str, Any]] = {
    "AAPL": {
        "company": "Apple Inc.",
        "document_name": "AAPL_10K_2024.pdf",
        "section": "Item 7. MD&A",
        "page_number": 2,
        "metrics": {
            "revenue": {2023: 383.29, 2024: 391.04, "label": "Total Net Sales (Revenue)"},
            "operating_income": {2023: 114.30, 2024: 123.22, "label": "Operating Income"},
            "net_income": {2024: 93.74, "label": "Net Income"},
            "services_revenue": {2023: 85.20, 2024: 96.17, "label": "Services Revenue"},
        },
    },
    "MSFT": {
        "company": "Microsoft Corporation",
        "document_name": "MSFT_10K_2024.pdf",
        "section": "Item 7. MD&A",
        "page_number": 2,
        "metrics": {
            "revenue": {2023: 211.92, 2024: 245.12, "label": "Total Revenue"},
            "operating_income": {2023: 88.52, 2024: 109.43, "label": "Operating Income"},
            "net_income": {2024: 88.14, "label": "Net Income"},
        },
    },
}


def detect_ticker(question: str, explicit_ticker: Optional[str] = None) -> Optional[str]:
    if explicit_ticker and explicit_ticker.upper() in VERIFIED_FINANCIALS:
        return explicit_ticker.upper()
    q_low = question.lower()
    for tkr, info in VERIFIED_FINANCIALS.items():
        comp_first = info["company"].split()[0].lower().rstrip(",.")
        if tkr.lower() in q_low or (len(comp_first) > 2 and comp_first in q_low):
            return tkr
    return None


def detect_metric(question: str) -> str:
    q_low = question.lower()
    if "services" in q_low:
        return "services_revenue"
    if "operating margin" in q_low:
        return "operating_margin"
    if "operating income" in q_low or "operating profit" in q_low:
        return "operating_income"
    if "net margin" in q_low or "profit margin" in q_low:
        return "net_margin"
    if "net income" in q_low:
        return "net_income"
    return "revenue"


def _latest_two_years(metric_dict: Dict[Any, Any]):
    years = sorted([k for k in metric_dict.keys() if isinstance(k, int)])
    if len(years) >= 2:
        return years[-2], years[-1]
    return None, None


def run_financial_calculation(
    question: str, explicit_ticker: Optional[str] = None
) -> Dict[str, Any]:
    """Run a deterministic Python calculation on verified 10-K / EDGAR XBRL figures."""
    ticker = detect_ticker(question, explicit_ticker)
    if not ticker:
        return {
            "supported": False,
            "reason": "Could not identify an indexed company for calculation.",
        }

    company_data = VERIFIED_FINANCIALS[ticker]
    metrics = company_data["metrics"]
    metric_key = detect_metric(question)

    if metric_key == "operating_margin":
        y1, y2 = _latest_two_years(metrics.get("revenue", {}))
        if not y1 or y1 not in metrics.get("operating_income", {}) or y2 not in metrics.get("operating_income", {}):
            return {"supported": False, "reason": "Insufficient operating margin years."}
        rev_2, op_2 = metrics["revenue"][y2], metrics["operating_income"][y2]
        rev_1, op_1 = metrics["revenue"][y1], metrics["operating_income"][y1]
        margin_2 = round((op_2 / rev_2) * 100, 2)
        margin_1 = round((op_1 / rev_1) * 100, 2)
        delta_bps = round((margin_2 - margin_1) * 100, 0)
        summary = (
            f"Deterministic Calculation ({company_data['company']} - Operating Margin): "
            f"FY{y2} Operating Margin was {margin_2}% (${op_2:.2f}B Operating Income / ${rev_2:.2f}B Revenue), "
            f"compared to {margin_1}% in FY{y1} (${op_1:.2f}B / ${rev_1:.2f}B), "
            f"representing a change of {margin_2 - margin_1:+.2f} percentage points ({delta_bps:+.0f} bps) [1]."
        )
        return {"supported": True, "ticker": ticker, "summary": summary}

    if metric_key == "net_margin":
        rev_dict = metrics.get("revenue", {})
        ni_dict = metrics.get("net_income", {})
        common_years = sorted([y for y in rev_dict if isinstance(y, int) and y in ni_dict])
        if not common_years:
            return {"supported": False, "reason": "Net income/revenue years unavailable."}
        y_latest = common_years[-1]
        rev_v, ni_v = rev_dict[y_latest], ni_dict[y_latest]
        margin = round((ni_v / rev_v) * 100, 2)
        summary = (
            f"Deterministic Calculation ({company_data['company']} - FY{y_latest} Net Profit Margin): "
            f"{margin}% (${ni_v:.2f}B Net Income / ${rev_v:.2f}B Revenue) [1]."
        )
        return {"supported": True, "ticker": ticker, "summary": summary}

    metric_info = metrics.get(metric_key, {})
    y1, y2 = _latest_two_years(metric_info)
    if not y1 or not y2:
        return {
            "supported": False,
            "reason": f"Metric '{metric_key}' does not have two comparative years.",
        }

    v1, v2 = metric_info[y1], metric_info[y2]
    abs_change = round(v2 - v1, 2)
    pct_change = round(((v2 - v1) / v1) * 100, 2)
    label = metric_info["label"]

    summary = (
        f"Deterministic Calculation ({company_data['company']} - {label}, FY{y1} to FY{y2}): "
        f"{label} changed from ${v1:.2f} billion in FY{y1} to ${v2:.2f} billion in FY{y2}, "
        f"an absolute change of ${abs_change:+.2f} billion ({pct_change:+.2f}%) [1]."
    )
    return {"supported": True, "ticker": ticker, "summary": summary}
