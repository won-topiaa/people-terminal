"""Read-only, opt-in access to data cleared for machine redistribution."""
from __future__ import annotations

import json
import os
import re
from html import escape
from typing import Any, Callable
from urllib.parse import quote, urlencode

from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError

BASE = "https://workersterminal.com"
MARKET_FIELDS = (
    "indices", "macro", "flows", "korea_insight", "leaders", "life", "etf",
    "schedule", "economic_calendar", "usd_view", "overnight", "foreign", "filings",
    "valuation", "exports", "retail", "themes", "kr_en", "world", "briefing",
)
RESEARCH_FIELDS = (
    "filings", "semiconductor_exports", "companies", "trade", "logistics",
    "investor_profiles", "ownership", "industry_exports", "industry_cycle",
)
DATASETS = {**{f"market.{key}": ("market", key) for key in MARKET_FIELDS},
            **{f"research.{key}": ("research", key) for key in RESEARCH_FIELDS},
            "etf": ("etf", None), "groups": ("groups", None), "onchain": ("onchain", None),
            "stock": ("stock", None)}
PAGE_SIZE = 25
RETAIL_SOURCE = "https://freesis.kofia.or.kr/stat/FreeSIS.do?parentDivId=MSIS10000000000000&serviceId="
RETAIL_META = {
    "source": "Korea Financial Investment Association (KOFIA)",
    "source_urls": [RETAIL_SOURCE + "STATSCU0100000070", RETAIL_SOURCE + "STATSCU0100000060"],
    "units": "Balances, daily changes and spark values are in 100 million KRW; "
             "w1, m1, credit_to_deposit and forced_sales_pct are percentages.",
}
DATASET_METADATA = {
    "market.retail": RETAIL_META,
    "market.exports": {
        "source": "Korea Customs Service, preliminary trade releases",
        "units": "exports, imports, balance, daily_avg and semis are in 100 million USD; "
                 "fields ending in _yoy are percentages; workdays are days.",
    },
    "research.trade": {
        "source": "UN Comtrade",
        "units": "usd is US dollars; kg is kilograms; fields ending in _pct are percentages.",
    },
}


class DataUnavailable(Exception):
    pass


def enabled() -> set[str]:
    """Every dataset is disabled until its redistribution rights are checked."""
    return set(os.environ.get("PT_AGENT_DATASETS", "").split(",")) & DATASETS.keys()


def citation_url(dataset: str, path: str = "", offset: int = 0) -> str:
    params = urlencode({"path": path, "offset": offset})
    return f"{BASE}/agent-data/{quote(dataset, safe='')}?{params}"


def _read_node(value, path: str):
    context = []
    def remember(node):
        if isinstance(node, dict):
            info = {key: node[key] for key in ("at", "date", "through", "year", "as_of", "source", "url", "unit")
                    if key in node and isinstance(node[key], (str, int, float))}
            if info:
                context.append(info)

    remember(value)
    if path:
        for token in path.split("/"):
            token = token.replace("~1", "/").replace("~0", "~")
            if isinstance(value, dict) and token in value:
                value = value[token]
            elif isinstance(value, list) and token.isascii() and token.isdigit() and int(token) < len(value):
                value = value[int(token)]
            else:
                raise ValueError("Data path not found")
            remember(value)
    return value, context


def _child_path(path: str, key: str) -> str:
    part = key.replace("~", "~0").replace("/", "~1")
    return f"{path}/{part}" if path else part


def read(dataset: str, path: str, offset: int, providers: dict[str, Callable]) -> dict:
    if dataset not in enabled():
        raise ValueError("Dataset unavailable or not enabled for redistribution")
    if len(path) > 1024 or offset < 0:
        raise ValueError("Invalid path or offset")
    provider, field = DATASETS[dataset]
    if dataset == "stock":
        code, _, subpath = path.partition("/")
        if not code:
            source = {"instructions": "Use a six-character Korean stock code as the first path segment, "
                                      "for example 005930. Use research.companies to discover codes."}
        elif not re.fullmatch(r"[0-9][0-9A-Z]{5}", code):
            raise ValueError("Invalid Korean stock code")
        else:
            source = providers[provider](code)
    else:
        source = providers[provider]()
    if not isinstance(source, dict):
        raise DataUnavailable("Dataset is temporarily unavailable")
    value = source.get(field) if field else source
    if value is None:
        raise DataUnavailable("Dataset is temporarily unavailable")
    node, context = _read_node(value, subpath if dataset == "stock" and path else path)
    if isinstance(node, dict):
        pairs = list(node.items())
    elif isinstance(node, list):
        pairs = [(str(i), item) for i, item in enumerate(node)]
    else:
        pairs = None
    if pairs is None:
        if offset:
            raise ValueError("Offset is only valid for a collection")
        result = node
        total = None
    else:
        total = len(pairs)
        if offset > total:
            raise ValueError("Offset exceeds collection length")
        result = []
        for key, item in pairs[offset:offset + PAGE_SIZE]:
            child = _child_path(path, key)
            if isinstance(item, (dict, list)):
                result.append({"key": key, "type": "object" if isinstance(item, dict) else "array",
                               "path": child, "url": citation_url(dataset, child)})
            else:
                result.append({"key": key, "value": item})
    return {
        "dataset": dataset, "path": path, "offset": offset, "total": total,
        "next_offset": offset + PAGE_SIZE if total is not None and offset + PAGE_SIZE < total else None,
        "citation_url": citation_url(dataset, path, offset),
        "note": "This page shows the latest available snapshot, not an immutable historical record. "
                "Check the data's own observation date, units and sources before citing.",
        "metadata": {key: source[key] for key in ("now", "at", "updated", "sources", "refresh", "stale")
                     if key in source},
        "context": context,
        **({"dataset_metadata": DATASET_METADATA[dataset]} if dataset in DATASET_METADATA else {}),
        "data": result,
    }


def create_mcp(reader: Callable[[str, str, int], dict]) -> FastMCP:
    mcp = FastMCP(
        "Workers Terminal",
        instructions="Read-only market data. Cite the returned citation_url and preserve observation dates and units. "
                     "Snapshots change over time and may be delayed or incomplete.",
        website_url=BASE,
        stateless_http=True,
        json_response=True,
        host="0.0.0.0",
        max_request_body_size=32768,
    )

    @mcp.tool()
    def list_datasets() -> dict[str, Any]:
        """List datasets explicitly cleared for redistribution and their citation pages."""
        return {"datasets": [{"id": name, "url": citation_url(name)} for name in sorted(enabled())],
                "guide": f"{BASE}/guide.html?lang=en"}

    @mcp.tool()
    def read_dataset(dataset: str, path: str = "", offset: int = 0) -> dict[str, Any]:
        """Read a dataset node. Follow child paths and next_offset to page through nested data."""
        try:
            return reader(dataset, path, offset)
        except (ValueError, DataUnavailable) as exc:
            raise ToolError(str(exc)) from exc

    return mcp


def html(result: dict) -> str:
    title = f"{result['dataset']} · Workers Terminal"
    payload = escape(json.dumps(result, ensure_ascii=False, indent=2))
    links = "".join(
        f'<li><a href="{escape(item["url"], quote=True)}">{escape(item["key"])}</a></li>'
        for item in result["data"] if isinstance(item, dict) and "url" in item
    ) if isinstance(result["data"], list) else ""
    next_offset = result["next_offset"]
    next_link = (f'<p><a href="{escape(citation_url(result["dataset"], result["path"], next_offset), quote=True)}">'
                 "Next page</a></p>") if next_offset is not None else ""
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><title>{escape(title)}</title>'
            f'<meta name="description" content="Workers Terminal data snapshot: {escape(result["dataset"], quote=True)}">'
            '</head><body><main>'
            f'<h1>{escape(title)}</h1><p>{escape(result["note"])}</p>{next_link}<ul>{links}</ul>'
            f'<pre>{payload}</pre></main></body></html>')
