# commonfloor_combined_scraper.py
import requests
from bs4 import BeautifulSoup
import csv
import re
import time
from urllib.parse import urljoin

BASE = "https://www.commonfloor.com"
START_URL = "https://www.commonfloor.com/mumbai-property/projects/status-ongoing"
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; DipeshScraper/1.0)"}

session = requests.Session()
session.headers.update(HEADERS)

def get_soup(url):
    r = session.get(url, timeout=25)
    r.raise_for_status()
    return BeautifulSoup(r.text, "html.parser")

def get_project_links(listing_url):
    soup = get_soup(listing_url)
    links = []
    for a in soup.find_all("a", href=True):
        if "/povp-" in a["href"]:
            full = urljoin(BASE, a["href"])
            if full not in links:
                links.append(full)
    next_page = None
    next_link = soup.select_one('link[rel="next"]')
    if next_link:
        next_page = urljoin(BASE, next_link["href"])
    return links, next_page

def extract_value(soup, label):
    tag = soup.find("small", string=re.compile(label, re.I))
    if tag:
        span = tag.find_next("span")
        if span:
            return span.get_text(" ", strip=True)
    return ""

def parse_unit_types(soup):
    """Parse individual BHK units from text or tables"""
    text = soup.get_text("\n", strip=True)
    pattern = re.compile(
        r'(\d+\s*BHK(?:\s*Apartment)?)\s*Availability\*?:\s*([A-Za-z ]+).*?(\d+(?:\s*-\s*\d+)?\s*sq\.?ft).*?(\d+\.\d+\s*Cr(?:\s*-\s*\d+\.\d+\s*Cr)?)',
        re.I | re.S,
    )
    units = []
    for m in pattern.finditer(text):
        bhk, avail, area, price = m.groups()
        units.append({
            "BHK": bhk.strip(),
            "Availability": avail.strip(),
            "Carpet Area": area.strip(),
            "Price": price.strip(),
        })
    return units

def parse_project(url):
    print(f"Scraping project: {url}")
    soup = get_soup(url)

    data = {
        "Developers": "",
        "Project Name": "",
        "RERA No": "",
        "Location": "",
        "Wing": "",
        "unit": "",
        "BHK": "",
        "Carpet Area": "",
        "Rate Per Sq Ft": "",
        "Price": "",
        "Expected Closure": "",
        "Possession": "",
        "Total Floors": "",
        "Remarks": "",
        "CTS no": "",
        "Contact Person Number": "",
        "Email": "",
        "URL": url,
    }

    # Project Name
    title = soup.select_one("title")
    if title:
        data["Project Name"] = title.get_text().split("|")[0].strip()

    # Developer
    for s in soup.find_all("script", string=True):
        if s.string and "builder_name" in s.string:
            m = re.search(r'"builder_name"\s*:\s*"([^"]+)"', s.string)
            if m:
                data["Developers"] = m.group(1).strip()
                break

    # Location
    for s in soup.find_all("script", string=True):
        if s.string and "localityName" in s.string:
            m = re.search(r'"localityName"\s*:\s*"([^"]+)"', s.string)
            if m:
                data["Location"] = m.group(1).strip()
                break

    # RERA
    data["RERA No"] = extract_value(soup, "RERA")

    # Units, BHK, Area, Price
    data["unit"] = extract_value(soup, "Total Units")
    data["BHK"] = extract_value(soup, r"^BHK$")
    data["Carpet Area"] = extract_value(soup, "Area")
    data["Price"] = extract_value(soup, "Price Range")

    # Possession & Floors
    data["Possession"] = extract_value(soup, "Possession")
    data["Total Floors"] = extract_value(soup, "Total Floors")

    # Unit details (per BHK)
    unit_types = parse_unit_types(soup)

    # Create combined rows
    rows = [data]
    for u in unit_types:
        row = data.copy()
        row.update({
            "BHK": u["BHK"],
            "Carpet Area": u["Carpet Area"],
            "Price": u["Price"],
            "Remarks": f"Availability: {u['Availability']}",
        })
        rows.append(row)

    return rows

def main():
    all_rows = []
    next_page = START_URL
    page_count = 0

    while next_page:
        print(f"\n🔹 Fetching listing page: {next_page}")
        project_links, next_page = get_project_links(next_page)
        print(f"   Found {len(project_links)} projects.")
        for link in project_links:
            try:
                project_rows = parse_project(link)
                all_rows.extend(project_rows)
                time.sleep(1.0)
            except Exception as e:
                print("   ⚠️ Error:", e)
        page_count += 1
        if not next_page or page_count >= 20:  # safety limit
            break
        time.sleep(2.0)

    # Write to CSV
    if all_rows:
        keys = list(all_rows[0].keys())
        with open("commonfloor_combined.csv", "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=keys)
            writer.writeheader()
            writer.writerows(all_rows)
        print(f"\n✅ Saved {len(all_rows)} rows to commonfloor_combined.csv")
    else:
        print("No rows scraped.")

if __name__ == "__main__":
    main()
