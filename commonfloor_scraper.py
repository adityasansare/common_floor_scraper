# commonfloor_scraper.py
import requests
from bs4 import BeautifulSoup
import time
import csv
import re
from urllib.parse import urljoin

BASE = "https://www.commonfloor.com"
LISTING_START = "https://www.commonfloor.com/mumbai-property/projects/status-ongoing"
USER_AGENT = "Mozilla/5.0 (compatible; Scraper/1.0; +https://example.com/bot)"

session = requests.Session()
session.headers.update({"User-Agent": USER_AGENT})

def get_soup(url):
    r = session.get(url, timeout=20)
    r.raise_for_status()
    return BeautifulSoup(r.text, "html.parser")

def extract_project_links_from_listing(soup):
    """Return list of absolute project overview URLs from a listing page soup."""
    links = []
    # Project tiles have anchor tags with href like /alag-endeavour-mumbai/povp-0c7ox4
    for a in soup.select("a.similarproj, .snb-projecttile a, a.cf-tracking-enabled"):
        href = a.get("href") or a.get("data-href")
        if href and "/povp-" in href:
            full = urljoin(BASE, href)
            links.append(full)
    # dedupe while preserving order
    seen = set()
    out = []
    for l in links:
        if l not in seen:
            seen.add(l)
            out.append(l)
    return out

def find_next_page(soup):
    # listing file had <link rel="next" href="/mumbai-property/projects/status-ongoing?page=2">
    next_link = soup.select_one('link[rel="next"]')
    if next_link and next_link.get("href"):
        return urljoin(BASE, next_link["href"])
    # fallback: look for pagination anchor with ?page=
    a = soup.find("a", string=re.compile(r"Next|›|>"))
    if a and a.get("href"):
        return urljoin(BASE, a["href"])
    return None

def parse_project_page(soup, url):
    """Parse the required fields from a project overview soup."""
    # Helper to clean text
    def t(el):
        return el.get_text(strip=True) if el else ""

    data = {
        "URL": url,
        "Developers": "",
        "Project Name": "",
        "RERA No": "",
        "Location": "",
        "Wing": "",
        "unit": "",
        "BHK": "",
        "Carpet Area": "",
        "Rate Per Sq Ft": "",
        "Price (Cr) - Sourcing": "",
        "Expected Closure": "",
        "Possession": "",
        "Total Floors": "",
        "Remarks": "",
        "CTS no": "",
        "Contact Person Number": "",
        "Email": ""
    }

    # Project name: page title or schema
    htitle = soup.select_one("title")
    if htitle:
        data["Project Name"] = htitle.get_text().split("|")[0].strip()

    # Developer / builder - many pages include builder info in scripts or in .pro_dls_info
    # check JSON in page (window.stateFromServer.query contains builder_name)
    scripts = soup.find_all("script", string=True)
    for s in scripts:
        txt = s.string
        if not txt:
            continue
        # try to find builder_name:"..."
        m = re.search(r'"builder_name"\s*:\s*"([^"]+)"', txt)
        if m:
            data["Developers"] = m.group(1).strip()
            break
    if not data["Developers"]:
        # fallback selector
        dev = soup.select_one(".cf-prop-builder, .prop-by, .builderName, .pro-agent")
        if dev:
            data["Developers"] = t(dev)

    # RERA: often in .rera-wrapper .rera_dls
    rera = soup.select_one(".rera-wrapper .rera_dls, .rera_dls")
    if rera:
        data["RERA No"] = t(rera)

    # Location: look for locality fields or meta json
    loc = soup.select_one("meta[property='og:description'], .prop-details-wrapper .subtext, .prop-details-wrapper li small + span")
    # better: check window.stateFromServer.query embedded JSON (in the HTML)
    for s in scripts:
        if s.string and "pageType" in s.string and "localityName" in s.string:
            # rough extraction of localityName
            m = re.search(r'"localityName"\s*:\s*"([^"]+)"', s.string)
            if m:
                data["Location"] = m.group(1)
            # builder_name handled earlier
            break
    if not data["Location"]:
        # fallback selector (many pages show area next to project tiles)
        lsel = soup.select_one(".prop-details-wrapper .subtext, .prop-details-wrapper li span")
        if lsel:
            data["Location"] = t(lsel)

    # Possession: small with label Possession
    poss = None
    for li in soup.select(".pro_dls_info li, .prop-details-wrapper li, .prop-details-wrapper .pro_dls_info li"):
        small = li.select_one("small")
        if small and "Possession" in small.get_text():
            poss = li.select_one("span")
            break
    if poss:
        data["Possession"] = t(poss)

    # Price range / Price (Cr)
    price = soup.select_one('.prop-details-wrapper li span:contains("Cr"), .prop-details-wrapper li:contains("Price Range") span')
    # the CSS :contains doesn't work with bs4; do manual search
    for li in soup.select(".prop-details-wrapper li, .pro_dls_info li"):
        small = li.select_one("small")
        stext = small.get_text(strip=True) if small else ""
        if "Price Range" in stext or "Price" in li.get_text():
            span = li.select_one("span")
            if span:
                data["Price (Cr) - Sourcing"] = t(span)
                break
    if not data["Price (Cr) - Sourcing"]:
        # try unit tables or price fields inside .textads
        ta = soup.select_one(".textads, .textads.subTile")
        if ta:
            data["Price (Cr) - Sourcing"] = t(ta)

    # Unit / BHK / Carpet Area: look into unit configuration table
    # Often exists under #house-details or .prounitdls
    unit_section = soup.select_one("#house-details, .prounitdls, .unitdetails, .prounitdls .body")
    if unit_section:
        # collect BHK list and carpet area range
        # find rows that say "BHK" or "Unit Types"
        bhk_el = soup.select_one(".prop-details-wrapper li:contains('BHK'), .pro_dls_info li:contains('BHK')")
        # fallback read "BHK" label earlier
        # We'll parse from page text: look for pattern like 'BHK' or 'Carpet Area'
        txt = unit_section.get_text(" | ", strip=True)
        # extract carpet area (e.g., '522 - 2330 sq.ft.' or '522 sq.ft')
        m_ca = re.search(r'(\d+(?:[\.,]\d+)?\s*(?:-|\sto)\s*\d+(?:[\.,]\d+)?\s*(?:sq\.?ft|sq\.?m))', txt, re.I)
        if m_ca:
            data["Carpet Area"] = m_ca.group(1)
        # BHK
        m_bhk = re.search(r'(\d+\s*(?:BHK|bhk))', txt, re.I)
        if m_bhk:
            data["BHK"] = m_bhk.group(1)

    # Total Floors
    tf = soup.find(string=re.compile(r"Total Floors", re.I))
    if tf:
        # find parent li or nearby span
        parent = tf.find_parent()
        if parent:
            sp = parent.find_next("span")
            if sp:
                data["Total Floors"] = sp.get_text(strip=True)

    # Expected Closure / Completion date - look for 'completion_date' in scripts or 'Expected Closure'
    for s in scripts:
        if s.string:
            m = re.search(r'"completion_date"\s*:\s*"([^"]+)"', s.string)
            if m:
                data["Expected Closure"] = m.group(1)
                break
    # Possession handled above.

    # Remarks, CTS no, Contact Person Number, Email: attempt to search raw text for keywords
    page_text = soup.get_text(" ", strip=True)
    # CTS no pattern (CTS often followed by number)
    m_cts = re.search(r'CTS\s*No\.?\s*[:\-]?\s*([A-Za-z0-9\-\s\/]+)', page_text, re.I)
    if m_cts:
        data["CTS no"] = m_cts.group(1).strip()

    # phone/email patterns (be cautious)
    m_phone = re.search(r'(\+?\d{2,4}[\s\-]?)?(\d{10})', page_text)
    if m_phone:
        data["Contact Person Number"] = m_phone.group(0)

    m_email = re.search(r'[\w\.-]+@[\w\.-]+\.\w+', page_text)
    if m_email:
        data["Email"] = m_email.group(0)

    # Rate Per Sq Ft: search text for 'per sq ft' or '/sq ft' or 'Rate'
    m_rate = re.search(r'([₹\d,\.]+)\s*(?:per\s*sq\s*ft|/sq\.?ft|per\s*ft|psf)', page_text, re.I)
    if m_rate:
        data["Rate Per Sq Ft"] = m_rate.group(1)

    # Remarks: any special notes from the 'remarks' selector if exists
    remarks_sel = soup.select_one(".remarks, .project-remarks, #remarks")
    if remarks_sel:
        data["Remarks"] = remarks_sel.get_text(" ", strip=True)

    # Wing / unit: attempt to find labels
    m_wing = re.search(r'Wing\s*[:\-]?\s*([A-Za-z0-9\-]+)', page_text, re.I)
    if m_wing:
        data["Wing"] = m_wing.group(1).strip()

    return data

def crawl_all(start_url, max_pages=None, delay=1.0):
    url = start_url
    all_project_urls = []
    page_count = 0
    while url:
        print("Fetching listing:", url)
        soup = get_soup(url)
        project_links = extract_project_links_from_listing(soup)
        print("  found", len(project_links), "project links on page")
        for p in project_links:
            if p not in all_project_urls:
                all_project_urls.append(p)
        page_count += 1
        if max_pages and page_count >= max_pages:
            break
        nxt = find_next_page(soup)
        if not nxt:
            break
        url = nxt
        time.sleep(delay)
    return all_project_urls

def main():
    print("Crawling listing pages to collect project URLs...")
    project_urls = crawl_all(LISTING_START, max_pages=None, delay=1.2)
    print("Total project URLs collected:", len(project_urls))

    results = []
    for i, pu in enumerate(project_urls, 1):
        try:
            print(f"[{i}/{len(project_urls)}] Fetching project:", pu)
            soup = get_soup(pu)
            data = parse_project_page(soup, pu)
            results.append(data)
        except Exception as e:
            print("Error fetching/parsing", pu, e)
        time.sleep(0.8)  # be polite

    # write CSV
    if results:
        keys = list(results[0].keys())
        with open("commonfloor_projects.csv", "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=keys)
            writer.writeheader()
            writer.writerows(results)
        print("Saved", len(results), "rows to commonfloor_projects.csv")
    else:
        print("No results to save.")

if __name__ == "__main__":
    main()
