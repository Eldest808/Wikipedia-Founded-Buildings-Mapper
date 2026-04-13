import wikipediaapi
import re
import json
import time
import os
from bs4 import BeautifulSoup
import folium
import pandas as pd
from tqdm import tqdm

# Configuration
USER_AGENT = "WikiFoundedBuildings/1.0 (your.email@example.com)"  # Change to your email
CATEGORIES = [
    "Buildings", "Skyscrapers", "Historic buildings", "Castles", "Palaces",
    "Churches", "Cathedrals", "Government buildings", "Museums", "Hospitals",
    "Universities and colleges", "Libraries", "Theatres"
]
MAX_PAGES = 3000          # Adjust as needed (higher = longer run)
SAVE_EVERY = 50
OUTPUT_CSV = "buildings_founded_dates.csv"
OUTPUT_MAP = "buildings_founded_map.html"
PROGRESS_FILE = "processed_founded_pages.json"

wiki = wikipediaapi.Wikipedia(
    language='en',
    user_agent=USER_AGENT,
    extract_format=wikipediaapi.ExtractFormat.WIKI
)

# Strong patterns focused on "founded" / "established"
FOUNDED_PATTERNS = [
    r'(?:founded|established).*?(\d{4})',                    # "founded in 1850" or "established 1923"
    r'{{start date\|(\d{4})',                                # Official {{start date}} template
    r'{{start date and age\|(\d{4})',
    r'\|founded\s*=\s*.*?(\d{4})',                           # Infobox parameter |founded=
    r'\|established\s*=\s*.*?(\d{4})',                       # Infobox |established=
    r'(c\.\s*\d{4}).*?(?:founded|established)',              # circa year with founded
    r'(\d{4}).*?(?:founded|established)',                    # year near the word
]

def extract_founded_date(page_text, page_title):
    """Extract only dates clearly associated with 'founded' or 'established'."""
    # First, search the raw wikitext for infobox parameters or direct mentions
    for pattern in FOUNDED_PATTERNS:
        matches = re.findall(pattern, page_text, re.IGNORECASE | re.DOTALL)
        if matches:
            # Take the first meaningful year
            for m in matches:
                if m and len(m.strip()) >= 4:
                    return m.strip()
    
    # Fallback: parse rendered HTML infobox for "founded" row
    try:
        page = wiki.page(page_title)
        html = page.html()
        if html:
            soup = BeautifulSoup(html, 'html.parser')
            infobox = soup.find('table', class_=re.compile(r'infobox', re.I))
            if infobox:
                for row in infobox.find_all('tr'):
                    cells = row.find_all(['th', 'td'])
                    row_text = ' '.join(cell.get_text() for cell in cells).lower()
                    if any(word in row_text for word in ['founded', 'established']):
                        for cell in cells:
                            text = cell.get_text()
                            for p in [r'(\d{4})', r'(\d{1,2} [A-Za-z]+ \d{4})', r'(c\.\s*\d{4})']:
                                m = re.search(p, text, re.I)
                                if m:
                                    return m.group(1).strip()
    except:
        pass
    return None

def get_coordinates(page):
    """Get lat/lon - prefers Wikidata then infobox."""
    try:
        if hasattr(page, 'coordinates') and page.coordinates:
            return page.coordinates.latitude, page.coordinates.longitude
        
        html = page.html()
        soup = BeautifulSoup(html, 'html.parser')
        geo = soup.find('span', class_='geo')
        if geo:
            lat, lon = map(float, geo.get_text().split(';'))
            return lat, lon
    except:
        pass
    return None, None

def crawl_category(category_title, visited=None, results=None):
    if visited is None:
        visited = set()
    if results is None:
        results = []

    if os.path.exists(PROGRESS_FILE):
        try:
            with open(PROGRESS_FILE, 'r') as f:
                visited = set(json.load(f))
        except:
            pass

    cat_page = wiki.page(f"Category:{category_title}")
    if not cat_page.exists():
        return results

    print(f"\nCrawling category: {category_title} ...")

    for member in list(cat_page.categorymembers.values()):
        if member.title in visited or len(results) >= MAX_PAGES:
            continue

        visited.add(member.title)
        time.sleep(0.6)  # Polite delay

        if member.ns == 0:  # Article namespace
            founded_date = extract_founded_date(member.text, member.title)
            if founded_date:
                lat, lon = get_coordinates(member)
                entry = {
                    "title": member.title,
                    "founded": founded_date,
                    "url": f"https://en.wikipedia.org/wiki/{member.title.replace(' ', '_')}",
                    "lat": lat,
                    "lon": lon,
                    "category": category_title
                }
                results.append(entry)
                print(f"✓ Found: {member.title} → Founded: {founded_date}")

        # Recurse into subcategories
        if member.ns == 14 and "Category:" in member.title and len(results) < MAX_PAGES:  # Subcategory
            subcat = member.title.replace("Category:", "")
            crawl_category(subcat, visited, results)

        # Save progress regularly
        if len(visited) % SAVE_EVERY == 0:
            with open(PROGRESS_FILE, 'w') as f:
                json.dump(list(visited), f)
            pd.DataFrame(results).to_csv(OUTPUT_CSV, index=False)

    return results

# === Run the crawler ===
print("Starting search for buildings with 'founded' / 'established' dates...\n")
all_results = []
for cat in CATEGORIES:
    if len(all_results) >= MAX_PAGES:
        break
    crawl_category(cat, results=all_results)

# Final save
df = pd.DataFrame(all_results)
df.to_csv(OUTPUT_CSV, index=False)
print(f"\nFinished! Found {len(all_results)} buildings with founded dates. Saved to {OUTPUT_CSV}")

# Generate map
if not df.empty:
    m = folium.Map(location=[30, 0], zoom_start=2, tiles="CartoDB positron")

    for _, row in df.iterrows():
        if pd.notna(row.get('lat')) and pd.notna(row.get('lon')):
            popup = f"""
            <strong>{row['title']}</strong><br>
            Founded: <b>{row['founded']}</b><br>
            <a href="{row['url']}" target="_blank">→ Wikipedia Page</a>
            """
            folium.Marker(
                [row['lat'], row['lon']],
                popup=folium.Popup(popup, max_width=350),
                tooltip=f"{row['title']} ({row['founded']})"
            ).add_to(m)

    m.save(OUTPUT_MAP)
    print(f"Interactive map saved as {OUTPUT_MAP} — open it in any browser!")
else:
    print("No buildings with founded dates were found in the crawled categories.")