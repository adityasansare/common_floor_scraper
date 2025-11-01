# commonfloor_scraper_unitdetail.py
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
    links = []
    # commonfloor project overview links typically contain '/povp-'
    for a in soup.find_all("a", href=True):
        href = a["href"]
        if "/povp-" in href:
            full = urljoin(BASE, href)
            links.append(full)
    # dedupe preserving order
    seen = set()
    out = []
    for l in links:
        if l not in seen:
            seen.add(l)
            out.append(l)
    return out

def find_next_page(soup):
    # try rel=next link tag
    next_link = soup.select_one('link[rel="next"]')
    if next_link and next_link.get("href"):
        return urljoin(BASE, next_link["href"])
    # fallback: find a pagination anchor that looks like next
    a = soup.find("a", string=re.compile(r"Next|›|>", re.I))
    if a and a.get("href"):
        return urljoin(BASE, a["href"])
    return None

def clean_text(el):
    return el.get_text(" ", strip=True) if el else ""

def extract_overall_ranges_from_text(text):
    """Find overall carpet area and price range in project text."""
    res_area = ""
    res_price = ""
    # carpet area pattern: e.g., "522 - 2330 sq.ft" or "522 sq.ft"
    m_area = re.search(r'(\d{2,5}(?:[\.,]\d+)?\s*(?:-\s*)?\s*\d{0,5}(?:[\.,]\d+)?\s*(?:sq\.?\.?\s*ft|sq\.?m|sq\.?\.?ft))', text, re.I)
    if m_area:
        res_area = m_area.group(1).strip()
    # price range like "2.05 Cr - 4.50 Cr" or "1.39 Cr"
    m_price = re.search(r'(\d+(?:[\.,]\d+)?\s*(?:Cr|cr|crore|Lakh|Lacs|Lakhs)?(?:\s*-\s*\d+(?:[\.,]\d+)?\s*(?:Cr|cr|crore|Lakh|Lacs|Lakhs)?)?)', text, re.I)
    if m_price:
        # To reduce false matches, we'll require presence of 'Cr' or 'Lakh' OR a context word 'Price' nearby
        candidate = m_price.group(1)
        # check context
        ctx_idx = text.lower().find(candidate.lower())
        ctx = text[max(0, ctx_idx-50):ctx_idx+len(candidate)+50].lower()
        if ("cr" in candidate.lower() or "lakh" in candidate.lower()) or ("price" in ctx):
            res_price = candidate.strip()
    return res_area, res_price

def parse_unit_types(soup):
    """Parse unit-type table/blocks and return a list of dicts:
       [{'BHK':'1 BHK', 'Availability':'Yes/Sold out', 'Carpet Area':'...', 'Price':'...', 'Floor Plans':'<url or empty>'}, ...]
    """
    out = []

    # Attempt 1: look for known wrappers / tables
    selectors = [
        "#house-details",
        ".prounitdls",
        ".unitdetails",
        ".project-unit-table",
        ".unit-config",
        ".prounitblock"
    ]
    unit_section = None
    for sel in selectors:
        unit_section = soup.select_one(sel)
        if unit_section:
            break

    # If not found, search for headings that mention "Unit Types" and take nearest container
    if not unit_section:
        heading = soup.find(lambda tag: tag.name in ["h2","h3","h4","h5","strong"] and "Unit Types" in tag.get_text())
        if heading:
            # assume next sibling contains the table
            unit_section = heading.find_next_sibling()
    # fallback: search for table with header mention 'Unit Types' anywhere
    if not unit_section:
        tables = soup.find_all("table")
        for t in tables:
            ths = " ".join([th.get_text(" ", strip=True) for th in t.find_all(["th","td"])])
            if "Unit" in ths and "Carpet" in ths:
                unit_section = t
                break

    if not unit_section:
        # try scanning the whole page for repeated blocks like "1 BHK Apartment"
        page_text = soup.get_text("\n", strip=True)
        # find block starts by lines with 'BHK' keyword
        lines = [l.strip() for l in page_text.splitlines() if l.strip()]
        # heuristic: find indices where line includes 'BHK'
        bhk_indices = [i for i,l in enumerate(lines) if re.search(r'\d+\s*BHK', l, re.I)]
        for idx in bhk_indices:
            # gather the next 6 lines as a small block
            block = " | ".join(lines[idx: idx+8])
            bhk_match = re.search(r'(\d+\s*BHK(?:\s*Apartment)?)', block, re.I)
            bhk = bhk_match.group(1).strip() if bhk_match else ""
            avail = ""
            m_av = re.search(r'Availability\*?:\s*([A-Za-z0-9 \-]+)', block, re.I)
            if m_av:
                avail = m_av.group(1).strip()
            # carpet area
            m_ca = re.search(r'(\d+(?:[\.,]\d+)?\s*(?:-\s*\d+(?:[\.,]\d+)?)?\s*(?:sq\.?ft|sq\.?m))', block, re.I)
            ca = m_ca.group(1).strip() if m_ca else ""
            # price
            m_p = re.search(r'(\d+(?:[\.,]\d+)?\s*(?:Cr|cr|crore|Lakh|Lacs|Lakhs)?(?:\s*-\s*\d+(?:[\.,]\d+)?\s*(?:Cr|cr|crore|Lakh|Lacs|Lakhs)?)?)', block, re.I)
            price = m_p.group(1).strip() if m_p else ""
            out.append({
                "BHK": bhk,
                "Availability": avail,
                "Carpet Area": ca,
                "Price": price,
                "Floor Plans": ""
            })
        return out

    # If we have a unit_section DOM, parse it:
    # Strategy: find rows (tr) or blocks (divs) that repeat and contain 'BHK' label
    # 1) Try table rows
    rows = unit_section.find_all("tr")
    if rows:
        for r in rows:
            text = r.get_text(" | ", strip=True)
            bhk_m = re.search(r'(\d+\s*BHK(?:\s*Apartment)?)', text, re.I)
            if bhk_m:
                bhk = bhk_m.group(1).strip()
                # Carpet area
                ca_m = re.search(r'(\d+(?:[\.,]\d+)?\s*(?:-\s*\d+(?:[\.,]\d+)?)?\s*(?:sq\.?ft|sq\.?m))', text, re.I)
                ca = ca_m.group(1).strip() if ca_m else ""
                # price
                p_m = re.search(r'(\d+(?:[\.,]\d+)?\s*(?:Cr|cr|crore|Lakh|Lacs|Lakhs)?(?:\s*-\s*\d+(?:[\.,]\d+)?\s*(?:Cr|cr|crore|Lakh|Lacs|Lakhs)?)?)', text, re.I)
                price = p_m.group(1).strip() if p_m else ""
                avail_m = re.search(r'Availability\*?:\s*([A-Za-z0-9 \-]+)', text, re.I)
                avail = avail_m.group(1).strip() if avail_m else ""
                out.append({
                    "BHK": bhk,
                    "Availability": avail,
                    "Carpet Area": ca,
                    "Price": price,
                    "Floor Plans": ""
                })
        if out:
            return out

    # 2) Try repeating div blocks inside unit_section
    # find child elements that contain 'BHK'
    for child in unit_section.find_all(recursive=False):
        ctext = child.get_text(" | ", strip=True)
        if re.search(r'\d+\s*BHK', ctext, re.I):
            bhk_m = re.search(r'(\d+\s*BHK(?:\s*Apartment)?)', ctext, re.I)
            bhk = bhk_m.group(1).strip() if bhk_m else ""
            ca_m = re.search(r'(\d+(?:[\.,]\d+)?\s*(?:-\s*\d+(?:[\.,]\d+)?)?\s*(?:sq\.?ft|sq\.?m))', ctext, re.I)
            ca = ca_m.group(1).strip() if ca_m else ""
            p_m = re.search(r'(\d+(?:[\.,]\d+)?\s*(?:Cr|cr|crore|Lakh|Lacs|Lakhs)?(?:\s*-\s*\d+(?:[\.,]\d+)?\s*(?:Cr|cr|crore|Lakh|Lacs|Lakhs)?)?)', ctext, re.I)
            price = p_m.group(1).strip() if p_m else ""
            avail_m = re.search(r'Availability\*?:\s*([A-Za-z0-9 \-]+)', ctext, re.I)
            avail = avail_m.group(1).strip() if avail_m else ""
            out.append({
                "BHK": bhk,
                "Availability": avail,
                "Carpet Area": ca,
                "Price": price,
                "Floor Plans": ""
            })
    # return whatever we parsed (possibly empty)
    return out

def parse_project_page(soup, url):
    data = {
        "URL": url,
        "Developers": "",
        "Project Name": "",
        "RERA No": "",
        "Location": "",
        "Wing": "",
        "unit": "",
        "BHK_overall": "",
        "Carpet Area_overall": "",
        "Rate Per Sq Ft": "",
        "Price_overall": "",
        "Expected Closure": "",
        "Possession": "",
        "Total Floors": "",
        "Total Units": "",
        "Remarks": "",
        "CTS no": "",
        "Contact Person Number": "",
        "Email": ""
    }

    # basic helpers
    title = soup.select_one("title")
    if title:
        data["Project Name"] = title.get_text().split("|")[0].strip()

    scripts = soup.find_all("script", string=True)
    # Developers from inline JSON if present
    for s in scripts:
        txt = s.string
        if not txt:
            continue
        m = re.search(r'"builder_name"\s*:\s*"([^"]+)"', txt)
        if m:
            data["Developers"] = m.group(1).strip()
            break
    if not data["Developers"]:
        dev = soup.select_one(".cf-prop-builder, .prop-by, .builderName, .pro-agent")
        if dev:
            data["Developers"] = clean_text(dev)

    # --- RERA ID Extraction (Improved) ---
    rera_tag = soup.select_one(".rera-wrapper .rera_dls, .rera_dls")
    if rera_tag:
        data["RERA No"] = rera_tag.get_text(strip=True)
    else:
        # fallback to handle cases where it's only in plain text
        text = soup.get_text(" ", strip=True)
        rera_match = re.search(r'RERA\s*(?:ID|No\.? )\s*[:\-]?\s*([A-Z0-9]+)', text, re.I)
        if rera_match:
            data["RERA No"] = rera_match.group(1).strip()


    # Location
    for s in scripts:
        if s.string and "localityName" in s.string:
            m = re.search(r'"localityName"\s*:\s*"([^"]+)"', s.string)
            if m:
                data["Location"] = m.group(1)
                break
    if not data["Location"]:
        loc = soup.select_one(".prop-details-wrapper .subtext, .location, .project-location")
        if loc:
            data["Location"] = clean_text(loc)

    # Possession
    poss = None
    for li in soup.select(".pro_dls_info li, .prop-details-wrapper li"):
        small = li.select_one("small")
        if small and "Possession" in small.get_text():
            poss = li.select_one("span")
            break
    if poss:
        data["Possession"] = clean_text(poss)

    # Total Floors
    tf_el = soup.find(string=re.compile(r"Total Floors", re.I))
    if tf_el:
        parent = tf_el.find_parent()
        if parent:
            sp = parent.find_next("span")
            if sp:
                data["Total Floors"] = clean_text(sp)

    # Total Units: search for label 'Total Units' and next numeric
    total_units_el = soup.find(string=re.compile(r"Total Units", re.I))
    if total_units_el:
        # find nearby number
        parent = total_units_el.find_parent()
        txt = parent.get_text(" ", strip=True) if parent else total_units_el
        m = re.search(r'(\d+)\s*Units?', txt, re.I)
        if m:
            data["Total Units"] = m.group(1)

    # Gather page plain text once
    page_text = soup.get_text(" ", strip=True)

    # Overall ranges
    overall_area, overall_price = extract_overall_ranges_from_text(page_text)
    data["Carpet Area_overall"] = overall_area
    data["Price_overall"] = overall_price

    # Rate per sq ft
    m_rate = re.search(r'([₹\d,\.]+\s*(?:per\s*sq\s*ft|/sq\.?ft|psf))', page_text, re.I)
    if m_rate:
        data["Rate Per Sq Ft"] = m_rate.group(1).strip()

    # CTS no
    m_cts = re.search(r'CTS\s*No\.?\s*[:\-]?\s*([A-Za-z0-9\-\s\/]+)', page_text, re.I)
    if m_cts:
        data["CTS no"] = m_cts.group(1).strip()

    # phone/email
    m_phone = re.search(r'(\+?\d{2,4}[\s\-]?)?(\d{10})', page_text)
    if m_phone:
        data["Contact Person Number"] = m_phone.group(0)
    m_email = re.search(r'[\w\.-]+@[\w\.-]+\.\w+', page_text)
    if m_email:
        data["Email"] = m_email.group(0)

    # Remarks
    remarks_sel = soup.select_one(".remarks, .project-remarks, #remarks")
    if remarks_sel:
        data["Remarks"] = remarks_sel.get_text(" ", strip=True)

    # Unit types parsing (detailed)
    unit_types = parse_unit_types(soup)
    # If unit types found, produce a concise list of BHKs for the master record
    if unit_types:
        bhk_list = []
        for u in unit_types:
            # normalize bhk text to number+ 'BHK'
            bhk_txt = u.get("BHK", "") or ""
            bhk_list.append(bhk_txt)
        data["BHK_overall"] = ", ".join(bhk_list)

    return data, unit_types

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

    projects = []
    unit_rows = []

    for i, pu in enumerate(project_urls, 1):
        try:
            print(f"[{i}/{len(project_urls)}] Fetching project:", pu)
            soup = get_soup(pu)
            proj_data, unit_types = parse_project_page(soup, pu)
            projects.append(proj_data)
            # add unit-type rows with FK via URL and Project Name
            for ut in unit_types:
                unit_rows.append({
                    "Project URL": pu,
                    "Project Name": proj_data.get("Project Name", ""),
                    "BHK": ut.get("BHK", ""),
                    "Availability": ut.get("Availability", ""),
                    "Carpet Area": ut.get("Carpet Area", ""),
                    "Price": ut.get("Price", ""),
                    "Floor Plans": ut.get("Floor Plans", "")
                })
        except Exception as e:
            print("Error fetching/parsing", pu, e)
        time.sleep(0.9)  # be polite

    # write master projects CSV
    if projects:
        keys = list(projects[0].keys())
        with open("commonfloor_projects.csv", "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=keys)
            writer.writeheader()
            writer.writerows(projects)
        print("Saved", len(projects), "rows to commonfloor_projects.csv")
    else:
        print("No project rows to save.")

    # write unit types CSV
    if unit_rows:
        keys = list(unit_rows[0].keys())
        with open("commonfloor_unit_types.csv", "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=keys)
            writer.writeheader()
            writer.writerows(unit_rows)
        print("Saved", len(unit_rows), "rows to commonfloor_unit_types.csv")
    else:
        print("No unit-type rows to save.")

if __name__ == "__main__":
    main()
