import sys
from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app)

EVAL_CASES = [
    {
        "id": 1,
        "category": "RAG - Supply Chain Risk (AAPL)",
        "payload": {"question": "What supply chain and manufacturing concentration risks does Apple highlight?", "ticker": "AAPL"},
        "expected_route": "rag",
        "expected_insufficient": False,
        "expected_ticker": "AAPL",
        "must_contain_any": ["asia", "china", "india", "vietnam", "outsourcing"],
    },
    {
        "id": 2,
        "category": "RAG - Regulatory Risk (AAPL)",
        "payload": {"question": "How could European Union regulations affect Apple App Store?", "ticker": "AAPL"},
        "expected_route": "rag",
        "expected_insufficient": False,
        "expected_ticker": "AAPL",
        "must_contain_any": ["digital markets act", "dma", "antitrust", "services"],
    },
    {
        "id": 3,
        "category": "RAG - Margin Commentary (AAPL)",
        "payload": {"question": "Why did Apple gross margin percentage increase in FY2024?", "ticker": "AAPL"},
        "expected_route": "rag",
        "expected_insufficient": False,
        "expected_ticker": "AAPL",
        "must_contain_any": ["46.21%", "services", "cost savings"],
    },
    {
        "id": 4,
        "category": "RAG - AI Infrastructure Risk (MSFT)",
        "payload": {"question": "What risks does Microsoft highlight regarding AI datacenter capital expenditures?", "ticker": "MSFT"},
        "expected_route": "rag",
        "expected_insufficient": False,
        "expected_ticker": "MSFT",
        "must_contain_any": ["depreciation", "gpu", "datacenter", "azure"],
    },
    {
        "id": 5,
        "category": "RAG - Cybersecurity Risk (MSFT)",
        "payload": {"question": "What cybersecurity threats and outage risks does Microsoft face?", "ticker": "MSFT"},
        "expected_route": "rag",
        "expected_insufficient": False,
        "expected_ticker": "MSFT",
        "must_contain_any": ["cyber", "azure", "microsoft 365", "trust"],
    },
    {
        "id": 6,
        "category": "Calculator - AAPL Revenue Change",
        "payload": {"question": "Calculate the change in revenue for Apple between 2023 and 2024", "ticker": "AAPL"},
        "expected_route": "calculator",
        "expected_insufficient": False,
        "expected_ticker": "AAPL",
        "must_contain_any": ["383.29", "391.04", "+2.02%"],
    },
    {
        "id": 7,
        "category": "Calculator - MSFT Revenue Change",
        "payload": {"question": "Calculate the change in revenue for Microsoft between 2023 and 2024", "ticker": "MSFT"},
        "expected_route": "calculator",
        "expected_insufficient": False,
        "expected_ticker": "MSFT",
        "must_contain_any": ["211.92", "245.12", "+15.67%"],
    },
    {
        "id": 8,
        "category": "Calculator - AAPL Operating Margin",
        "payload": {"question": "What was Apple operating margin in 2024 vs 2023?", "ticker": "AAPL"},
        "expected_route": "calculator",
        "expected_insufficient": False,
        "expected_ticker": "AAPL",
        "must_contain_any": ["31.51%", "29.82%"],
    },
    {
        "id": 9,
        "category": "Calculator - MSFT Operating Income Growth",
        "payload": {"question": "Calculate the percentage change in operating income for Microsoft from 2023 to 2024", "ticker": "MSFT"},
        "expected_route": "calculator",
        "expected_insufficient": False,
        "expected_ticker": "MSFT",
        "must_contain_any": ["88.52", "109.43", "+23.62%"],
    },
    {
        "id": 10,
        "category": "Refusal - Unindexed Private Entity",
        "payload": {"question": "How many Starlink satellites did SpaceX launch in 2024?"},
        "expected_route": "rag",
        "expected_insufficient": True,
        "expected_ticker": None,
        "must_contain_any": ["cannot find sufficient evidence"],
    },
    {
        "id": 11,
        "category": "Refusal - Out of Domain Question",
        "payload": {"question": "What was Valve Steam Deck hardware unit sales count in 2024?"},
        "expected_route": "rag",
        "expected_insufficient": True,
        "expected_ticker": None,
        "must_contain_any": ["cannot find sufficient evidence"],
    },
]


def run_evaluation() -> int:
    passed = 0
    total = len(EVAL_CASES) + 1
    print(f"Running FinSight Evaluation Suite ({total} test cases)...")
    print("-" * 72)

    for case in EVAL_CASES:
        res = client.post("/ask", json=case["payload"])
        if res.status_code != 200:
            print(f"[FAIL] Case {case['id']} ({case['category']}): HTTP {res.status_code}")
            continue

        data = res.json()
        route_ok = data["route_used"] == case["expected_route"]
        insuff_ok = data["insufficient_evidence"] == case["expected_insufficient"]
        ans_low = data["answer"].lower()
        keyword_ok = any(k in ans_low for k in case["must_contain_any"])

        cite_ok = True
        if case["expected_ticker"]:
            cite_ok = (
                len(data["citations"]) > 0
                and data["citations"][0]["ticker"] == case["expected_ticker"]
            )

        if route_ok and insuff_ok and keyword_ok and cite_ok:
            passed += 1
            print(f"[PASS] Case {case['id']:02d} | {case['category']:38s} | route={data['route_used']}")
        else:
            print(f"[FAIL] Case {case['id']:02d} | {case['category']}")
            print(f"       route_ok={route_ok}, insuff_ok={insuff_ok}, keyword_ok={keyword_ok}, cite_ok={cite_ok}")
            print(f"       Answer: {data['answer']}")

    bad_res = client.post("/ask", json={"question": "Hi"})
    if bad_res.status_code == 422:
        passed += 1
        print(f"[PASS] Case 12 | API Input Validation (HTTP 422)        | status=422")
    else:
        print(f"[FAIL] Case 12 | Expected HTTP 422, got {bad_res.status_code}")

    print("-" * 72)
    print(f"Evaluation Summary: {passed}/{total} checks passed.")
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(run_evaluation())
