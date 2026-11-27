"""문헌 데이터 소스 어댑터와 수집기.

어댑터는 search(query, from_date, to_date, limit) -> list[PaperData] 만 구현한다.
우선순위: OpenAlex → arXiv → PubMed → Crossref → Semantic Scholar (DOI 기준 병합, 앞선 소스 우선).
각 소스의 호출 제한을 지키기 위해 어댑터별 최소 호출 간격을 둔다."""
import html
import logging
import re
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import date

import httpx

log = logging.getLogger("pensieve.literature")


@dataclass
class PaperData:
    title: str
    source: str
    authors: list[str] = field(default_factory=list)
    journal: str = ""
    published_date: date | None = None
    abstract: str = ""
    doi: str | None = None
    url: str = ""
    oa_pdf_url: str = ""


def norm_doi(doi: str | None) -> str | None:
    if not doi:
        return None
    d = re.sub(r"^https?://(dx\.)?doi\.org/", "", doi.strip(), flags=re.I).lower()
    return d or None


def title_key(title: str) -> str:
    return re.sub(r"[^a-z0-9가-힣]+", "", title.lower())[:300]


def _parse_date(s: str | None) -> date | None:
    if not s:
        return None
    m = re.match(r"(\d{4})(?:-(\d{1,2}))?(?:-(\d{1,2}))?", s)
    if not m:
        return None
    try:
        return date(int(m.group(1)), int(m.group(2) or 1), int(m.group(3) or 1))
    except ValueError:
        return None


def _strip_tags(s: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s or ""))).strip()


class Adapter:
    name = ""
    min_interval = 1.0  # 초 — 소스별 호출 제한 준수

    def __init__(self, contact_email: str = "", api_key: str = "", client: httpx.Client | None = None):
        self.contact_email, self.api_key = contact_email, api_key
        ua = "PENSIEVE-research-app/0.1" + (f" (mailto:{contact_email})" if contact_email else "")
        self.client = client or httpx.Client(timeout=30, headers={"User-Agent": ua}, follow_redirects=True)
        self._last = 0.0

    def _get(self, url: str, params: dict, headers: dict | None = None) -> httpx.Response:
        wait = self.min_interval - (time.monotonic() - self._last)
        if wait > 0:
            time.sleep(wait)
        r = self.client.get(url, params=params, headers=headers)
        self._last = time.monotonic()
        if r.status_code == 429:  # 호출 제한: 한 번만 물러났다가 재시도
            time.sleep(min(float(r.headers.get("retry-after", 5) or 5), 30))
            r = self.client.get(url, params=params, headers=headers)
            self._last = time.monotonic()
        r.raise_for_status()
        return r

    def search(self, query: str, from_date: date, to_date: date, limit: int = 25, sort: str = "date") -> list[PaperData]:
        """sort: "date"(최신순, 관심 영역 수집) | "relevance"(관련도순, 직접 검색)"""
        raise NotImplementedError


class OpenAlexAdapter(Adapter):
    name = "openalex"
    min_interval = 0.15  # 10 req/s 제한

    def search(self, query, from_date, to_date, limit=25, sort="date"):
        params = {"search": query, "per-page": min(limit, 50),
                  "filter": f"from_publication_date:{from_date},to_publication_date:{to_date}"}
        if sort == "date":
            params["sort"] = "publication_date:desc"  # 생략하면 OpenAlex 관련도순
        if self.contact_email:
            params["mailto"] = self.contact_email
        return self.parse(self._get("https://api.openalex.org/works", params).json())

    @staticmethod
    def parse(data: dict) -> list[PaperData]:
        out = []
        for w in data.get("results", []):
            if not w.get("title"):
                continue
            inv = w.get("abstract_inverted_index") or {}
            pos = sorted((p, word) for word, ps in inv.items() for p in ps)
            loc = w.get("primary_location") or {}
            oa = w.get("open_access") or {}
            doi = norm_doi(w.get("doi"))
            out.append(PaperData(
                title=_strip_tags(w["title"]), source="openalex",
                authors=[a["author"]["display_name"] for a in w.get("authorships", []) if a.get("author")][:20],
                journal=((loc.get("source") or {}).get("display_name") or ""),
                published_date=_parse_date(w.get("publication_date")),
                abstract=" ".join(word for _, word in pos), doi=doi,
                url=(f"https://doi.org/{doi}" if doi else (loc.get("landing_page_url") or w.get("id", ""))),
                oa_pdf_url=(loc.get("pdf_url") or oa.get("oa_url") or "") if oa.get("is_oa") else ""))
        return out


class ArxivAdapter(Adapter):
    name = "arxiv"
    min_interval = 3.0  # arXiv API 권고: 3초 간격
    NS = {"a": "http://www.w3.org/2005/Atom", "x": "http://arxiv.org/schemas/atom"}

    def search(self, query, from_date, to_date, limit=25, sort="date"):
        rng = f"submittedDate:[{from_date:%Y%m%d}0000 TO {to_date:%Y%m%d}2359]"
        if sort == "relevance":  # 문장형 검색어: 낱말을 모두 포함(구절 일치는 너무 엄격)
            words = [w for w in re.findall(r"[\w\-]+", query) if len(w) > 1][:8] or [query]
            q = " AND ".join(f"all:{w}" for w in words)
        else:
            q = f'all:"{query}"'
        params = {"search_query": f"({q}) AND {rng}", "sortBy": "relevance" if sort == "relevance" else "submittedDate",
                  "sortOrder": "descending", "max_results": min(limit, 50)}
        return self.parse(self._get("https://export.arxiv.org/api/query", params).text)

    @classmethod
    def parse(cls, xml_text: str) -> list[PaperData]:
        out = []
        for e in ET.fromstring(xml_text).findall("a:entry", cls.NS):
            t = lambda tag: re.sub(r"\s+", " ", (e.findtext(tag, "", cls.NS) or "")).strip()  # noqa: E731
            link = t("a:id")
            pdf = next((l.get("href") for l in e.findall("a:link", cls.NS) if l.get("title") == "pdf"), "")
            out.append(PaperData(
                title=t("a:title"), source="arxiv",
                authors=[a.findtext("a:name", "", cls.NS) for a in e.findall("a:author", cls.NS)][:20],
                journal=t("x:journal_ref") or "arXiv (preprint)", published_date=_parse_date(t("a:published")),
                abstract=t("a:summary"), doi=norm_doi(t("x:doi")), url=link, oa_pdf_url=pdf or ""))
        return [p for p in out if p.title]


class PubMedAdapter(Adapter):
    name = "pubmed"
    min_interval = 0.4  # 키 없이 3 req/s
    BASE = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"

    def _common(self):
        p = {"tool": "pensieve"}
        if self.contact_email:
            p["email"] = self.contact_email
        if self.api_key:
            p["api_key"] = self.api_key
        return p

    def search(self, query, from_date, to_date, limit=25, sort="date"):
        r = self._get(f"{self.BASE}/esearch.fcgi", {
            **self._common(), "db": "pubmed", "term": query, "retmode": "json", "retmax": min(limit, 50),
            "sort": "pub_date" if sort == "date" else "relevance", "datetype": "pdat", "mindate": f"{from_date:%Y/%m/%d}", "maxdate": f"{to_date:%Y/%m/%d}"})
        ids = r.json().get("esearchresult", {}).get("idlist", [])
        if not ids:
            return []
        r = self._get(f"{self.BASE}/efetch.fcgi", {**self._common(), "db": "pubmed", "id": ",".join(ids), "retmode": "xml"})
        return self.parse(r.text)

    MONTHS = {m: i + 1 for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split())}

    @classmethod
    def parse(cls, xml_text: str) -> list[PaperData]:
        out = []
        for art in ET.fromstring(xml_text).findall(".//PubmedArticle"):
            title = "".join(art.find(".//ArticleTitle").itertext()).strip() if art.find(".//ArticleTitle") is not None else ""
            if not title:
                continue
            abstract = " ".join("".join(a.itertext()).strip() for a in art.findall(".//Abstract/AbstractText"))
            pmid = art.findtext(".//PMID", "")
            doi = next((i.text for i in art.findall(".//ArticleId") if i.get("IdType") == "doi"), None)
            pd = art.find(".//JournalIssue/PubDate")
            d = None
            if pd is not None and pd.findtext("Year"):
                mon = pd.findtext("Month", "1")
                m = int(mon) if mon.isdigit() else cls.MONTHS.get(mon[:3].lower(), 1)
                day = pd.findtext("Day", "1")
                try:
                    d = date(int(pd.findtext("Year")), m, int(day) if day.isdigit() else 1)
                except ValueError:
                    d = None
            if d is None:
                ad = art.find(".//ArticleDate")
                if ad is not None:
                    d = _parse_date(f"{ad.findtext('Year')}-{ad.findtext('Month')}-{ad.findtext('Day')}")
            authors = [f"{a.findtext('ForeName', '')} {a.findtext('LastName', '')}".strip()
                       for a in art.findall(".//AuthorList/Author") if a.findtext("LastName")]
            out.append(PaperData(title=title, source="pubmed", authors=authors[:20],
                                 journal=art.findtext(".//Journal/Title", ""), published_date=d, abstract=abstract,
                                 doi=norm_doi(doi), url=f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/"))
        return out


class CrossrefAdapter(Adapter):
    name = "crossref"
    min_interval = 0.5

    def search(self, query, from_date, to_date, limit=25, sort="date"):
        params = {"query.bibliographic": query, "rows": min(limit, 50),
                  "filter": f"from-pub-date:{from_date},until-pub-date:{to_date},type:journal-article"}
        if sort == "date":
            params.update(sort="published", order="desc")  # 생략하면 Crossref 관련도순
        if self.contact_email:
            params["mailto"] = self.contact_email
        return self.parse(self._get("https://api.crossref.org/works", params).json())

    @staticmethod
    def parse(data: dict) -> list[PaperData]:
        out = []
        for it in data.get("message", {}).get("items", []):
            title = _strip_tags((it.get("title") or [""])[0])
            if not title:
                continue
            parts = ((it.get("published") or it.get("issued") or {}).get("date-parts") or [[None]])[0]
            d = None
            if parts and parts[0]:
                try:
                    d = date(parts[0], parts[1] if len(parts) > 1 else 1, parts[2] if len(parts) > 2 else 1)
                except (ValueError, TypeError):
                    d = None
            doi = norm_doi(it.get("DOI"))
            out.append(PaperData(
                title=title, source="crossref",
                authors=[f"{a.get('given', '')} {a.get('family', '')}".strip() for a in it.get("author", [])][:20],
                journal=(it.get("container-title") or [""])[0], published_date=d,
                abstract=_strip_tags(it.get("abstract", "")), doi=doi,
                url=f"https://doi.org/{doi}" if doi else it.get("URL", "")))
        return out


class SemanticScholarAdapter(Adapter):
    name = "semanticscholar"
    min_interval = 1.1  # 키 없이 공유 풀 — 보수적으로 1 req/s

    def search(self, query, from_date, to_date, limit=25, sort="date"):  # Semantic Scholar 는 항상 관련도순
        headers = {"x-api-key": self.api_key} if self.api_key else None
        r = self._get("https://api.semanticscholar.org/graph/v1/paper/search", {
            "query": query, "limit": min(limit, 50), "publicationDateOrYear": f"{from_date}:{to_date}",
            "fields": "title,abstract,authors,venue,publicationDate,externalIds,url,openAccessPdf"}, headers)
        return self.parse(r.json())

    @staticmethod
    def parse(data: dict) -> list[PaperData]:
        out = []
        for p in data.get("data") or []:
            if not p.get("title"):
                continue
            doi = norm_doi((p.get("externalIds") or {}).get("DOI"))
            out.append(PaperData(
                title=p["title"], source="semanticscholar", authors=[a["name"] for a in p.get("authors") or []][:20],
                journal=p.get("venue") or "", published_date=_parse_date(p.get("publicationDate")),
                abstract=p.get("abstract") or "", doi=doi,
                url=f"https://doi.org/{doi}" if doi else (p.get("url") or ""),
                oa_pdf_url=(p.get("openAccessPdf") or {}).get("url") or ""))
        return out


ADAPTERS = {a.name: a for a in (OpenAlexAdapter, ArxivAdapter, PubMedAdapter, CrossrefAdapter, SemanticScholarAdapter)}


def merge(papers: list[PaperData]) -> list[PaperData]:
    """DOI(없으면 정규화한 제목) 기준 병합. 먼저 온(우선순위가 높은 소스의) 메타데이터를 유지하고 빈 필드만 채운다."""
    by_key: dict[str, PaperData] = {}
    out: list[PaperData] = []
    sources: dict[int, list[str]] = {}
    for p in papers:
        keys = [k for k in (p.doi and f"doi:{p.doi}", f"t:{title_key(p.title)}") if k]
        hit = next((by_key[k] for k in keys if k in by_key), None)
        if hit is None:
            out.append(p)
            sources[id(p)] = [p.source]
            hit = p
        else:
            for f in ("abstract", "journal", "doi", "url", "oa_pdf_url", "published_date"):
                if not getattr(hit, f) and getattr(p, f):
                    setattr(hit, f, getattr(p, f))
            if not hit.authors:
                hit.authors = p.authors
            if p.source not in sources[id(hit)]:
                sources[id(hit)].append(p.source)
        for k in keys:
            by_key.setdefault(k, hit)
    for p in out:
        p.source = ",".join(sources[id(p)])
    return out
