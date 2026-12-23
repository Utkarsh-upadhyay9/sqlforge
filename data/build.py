"""Build the two sample databases. Deterministic: the custom questions' reference answers depend on it.

harbor: a tool shop's order system with the mess real ones have. library: small and clean.
python data/build.py
"""

import random
import sqlite3
from datetime import date, timedelta
from pathlib import Path

HERE = Path(__file__).parent

HARBOR = """
CREATE TABLE cust (
  id INTEGER PRIMARY KEY,
  nm TEXT,
  email TEXT,
  city TEXT,
  st TEXT, -- state, typed in by hand
  seg TEXT, -- segment: business (B2B) or consumer
  created TEXT, -- YYYY-MM-DD, or MM/DD/YYYY from the old system
  ref_id INTEGER REFERENCES cust(id), -- customer who referred this one
  status TEXT -- A active, I inactive, X test account
);
CREATE TABLE cat (
  id INTEGER PRIMARY KEY,
  name TEXT,
  parent_id INTEGER REFERENCES cat(id) -- NULL for top-level categories
);
CREATE TABLE prod (
  sku TEXT PRIMARY KEY,
  name TEXT,
  cat_id INTEGER REFERENCES cat(id),
  price TEXT, -- list price in USD, sometimes with $ and commas
  cost REAL, -- standard cost in USD
  disc TEXT, -- Y if discontinued, otherwise blank or NULL
  wt INTEGER -- weight in grams
);
CREATE TABLE tag (
  id INTEGER PRIMARY KEY,
  name TEXT
);
CREATE TABLE prod_tag (
  sku TEXT REFERENCES prod(sku),
  tag_id INTEGER REFERENCES tag(id),
  PRIMARY KEY (sku, tag_id)
);
CREATE TABLE supp (
  id INTEGER PRIMARY KEY,
  name TEXT,
  country TEXT
);
CREATE TABLE prod_supp (
  sku TEXT REFERENCES prod(sku),
  supp_id INTEGER REFERENCES supp(id),
  cost REAL, -- what this supplier charges per unit, USD
  lead INTEGER, -- lead time in days
  PRIMARY KEY (sku, supp_id)
);
CREATE TABLE store (
  id INTEGER PRIMARY KEY,
  name TEXT,
  city TEXT,
  st TEXT
);
CREATE TABLE emp (
  id INTEGER PRIMARY KEY,
  name TEXT,
  title TEXT,
  mgr_id INTEGER REFERENCES emp(id), -- manager
  store_id INTEGER REFERENCES store(id),
  hired TEXT
);
CREATE TABLE inv (
  store_id INTEGER REFERENCES store(id),
  sku TEXT REFERENCES prod(sku),
  qty INTEGER, -- units on hand
  PRIMARY KEY (store_id, sku)
);
CREATE TABLE ord (
  id INTEGER PRIMARY KEY,
  cust_id INTEGER REFERENCES cust(id),
  emp_id INTEGER REFERENCES emp(id), -- salesperson, NULL for web orders
  store_id INTEGER REFERENCES store(id), -- NULL for web orders
  dt TEXT, -- order date
  status TEXT, -- pending, shipped, delivered or cancelled; case and spelling vary
  chan TEXT -- web, store or phone
);
CREATE TABLE ord_item (
  id INTEGER PRIMARY KEY,
  ord_id INTEGER REFERENCES ord(id),
  sku TEXT REFERENCES prod(sku),
  qty INTEGER, -- units ordered
  price REAL, -- unit price charged, USD; net sales = qty * price * (1 - disc)
  disc REAL -- discount as a fraction, NULL means none
);
CREATE TABLE pay (
  id INTEGER PRIMARY KEY,
  ord_id INTEGER REFERENCES ord(id),
  amt INTEGER, -- US cents
  method TEXT,
  status TEXT, -- ok, failed or refunded
  dt TEXT
);
CREATE TABLE ship (
  id INTEGER PRIMARY KEY,
  ord_id INTEGER REFERENCES ord(id),
  carrier TEXT,
  shipped TEXT,
  delivered TEXT -- NULL while in transit
);
CREATE TABLE ret (
  id INTEGER PRIMARY KEY,
  item_id INTEGER REFERENCES ord_item(id),
  qty INTEGER, -- units returned
  reason TEXT,
  dt TEXT
);
CREATE TABLE review (
  id INTEGER PRIMARY KEY,
  cust_id INTEGER REFERENCES cust(id),
  sku TEXT REFERENCES prod(sku),
  rating INTEGER, -- 1 to 5
  dt TEXT
);
"""

LIBRARY = """
CREATE TABLE author (
  id INTEGER PRIMARY KEY,
  name TEXT,
  country TEXT
);
CREATE TABLE book (
  id INTEGER PRIMARY KEY,
  title TEXT,
  author_id INTEGER REFERENCES author(id),
  genre TEXT,
  year INTEGER
);
CREATE TABLE member (
  id INTEGER PRIMARY KEY,
  name TEXT,
  joined TEXT
);
CREATE TABLE loan (
  id INTEGER PRIMARY KEY,
  book_id INTEGER REFERENCES book(id),
  member_id INTEGER REFERENCES member(id),
  borrowed TEXT,
  returned TEXT -- NULL while on loan
);
"""

FIRST = "Ana Ben Carla Dev Elena Farid Grace Hugo Ines Jonas Kemi Liam Mei Noor Omar Priya Quinn Rosa Sam Tara Umar Vera Wen Yusuf Zoe".split()
LAST = "Alvarez Brandt Chen Diaz Evans Fischer Gupta Haddad Ivanov Jensen Kim Lopez Mbeki Novak Okafor Park Quist Rossi Silva Tanaka".split()
STATES = {
    "CA": (["CA", "CA", "Calif.", "california"], ["Oakland", "San Diego", "Fresno"]),
    "NY": (["NY", "NY", "New York", "ny"], ["Buffalo", "Albany", "New York"]),
    "WA": (["WA", "WA", "Wash.", "Washington"], ["Seattle", "Tacoma", "Spokane"]),
    "TX": (["TX", "TX", "tx", "Texas"], ["Austin", "Dallas", "Houston"]),
    "OR": (["OR"], ["Portland", "Salem"]),
}


def create(name: str, ddl: str) -> sqlite3.Connection:
    path = HERE / f"{name}.sqlite"
    path.unlink(missing_ok=True)
    con = sqlite3.connect(path)
    con.executescript(ddl)
    return con


def insert(con: sqlite3.Connection, table: str, rows: list[tuple]) -> None:
    con.executemany(f"INSERT INTO {table} VALUES ({', '.join('?' * len(rows[0]))})", rows)


def harbor() -> None:
    r = random.Random(7)
    con = create("harbor", HARBOR)

    def day(start: date, end: date) -> date:
        return start + timedelta(r.randrange((end - start).days + 1))

    cust = []
    for i in range(1, 161):
        name = f"{FIRST[i % 25]} {LAST[(i * 7 + i // 20) % 20]}"
        spellings, cities = STATES[r.choice(list(STATES))]
        created = day(date(2021, 1, 1), date(2024, 12, 31))
        cust.append((
            i, name, None if r.random() < 0.08 else f"{name.lower().replace(' ', '.')}{i}@example.com", r.choice(cities),
            r.choice(spellings), r.choice(["B2B", "b2b", "Consumer", "Consumer", "consumer", None]),
            created.strftime("%m/%d/%Y") if r.random() < 0.3 else created.isoformat(),
            r.randrange(1, i) if i > 10 and r.random() < 0.35 else None, r.choices("AIX", [80, 15, 5])[0],
        ))
    insert(con, "cust", cust)

    insert(con, "cat", [
        (1, "Tools", None), (2, "Hand Tools", 1), (3, "Power Tools", 1), (4, "Marine", None), (5, "Rope", 4),
        (6, "Hardware", 4), (7, "Safety", None), (8, "Gloves", 7), (9, "Eyewear", 7), (10, "Paint", None),
    ])
    names = {
        2: ["Claw Hammer", "Hand Saw", "Chisel Set", "Pipe Wrench", "Tape Measure", "Block Plane", "Pry Bar", "Socket Set"],
        3: ["Cordless Drill", "Circular Saw", "Orbital Sander", "Heat Gun", "Rotary Hammer", "Table Saw", "Bench Grinder"],
        5: ["Dock Line", "Anchor Rope", "Bungee Cord", "Tow Strap", "Marine Twine"],
        6: ["Cleat", "Shackle", "Snap Hook", "Turnbuckle", "Bilge Pump", "Anchor", "Winch"],
        8: ["Work Gloves", "Welding Gloves", "Nitrile Gloves", "Winter Gloves"],
        9: ["Safety Glasses", "Welding Goggles", "Face Shield"],
        10: ["Hull Paint", "Primer", "Varnish", "Wood Stain", "Paint Roller", "Masking Tape"],
    }
    prod, listed = [], {}
    for cat_id, products in names.items():
        for name in products:
            sku = f"{'HT PW .. RP HW .. GL EY PT'.split()[cat_id - 2]}-{len(prod) + 101}"
            price = round(r.uniform(4, 90) * (12 if cat_id == 3 or name in ("Winch", "Bilge Pump") else 1), 2)
            listed[sku] = price
            text = r.choice([f"{price:.2f}", f"{price:.2f}", f"${price:,.2f}", f"{price:,.2f}"])
            prod.append((sku, name, cat_id, text, round(price * r.uniform(0.4, 0.75), 2),
                         r.choices(["Y", "", None], [15, 45, 40])[0], r.randrange(50, 15000)))
    insert(con, "prod", prod)
    skus = [p[0] for p in prod]

    tags = ["bestseller", "eco", "clearance", "heavy-duty", "new", "imported"]
    insert(con, "tag", list(enumerate(tags, 1)))
    insert(con, "prod_tag", [(s, t) for s in skus for t in sorted(r.sample(range(1, 7), r.choice([0, 1, 1, 2, 3])))])

    insert(con, "supp", [
        (1, "Nordhavn Supply", "Denmark"), (2, "Pacific Tool Co", "USA"), (3, "Kowloon Metals", "China"),
        (4, "Rheinwerk", "Germany"), (5, "Baja Marine", "Mexico"), (6, "Great Lakes Industrial", "USA"), (7, "Osaka Precision", "Japan"),
    ])
    insert(con, "prod_supp", [
        (p[0], s, round(p[4] * r.uniform(0.85, 1.2), 2), r.randrange(3, 60)) for p in prod for s in sorted(r.sample(range(1, 7), r.choice([1, 1, 2, 3])))
    ])

    insert(con, "store", [(1, "Harbor Oakland", "Oakland", "CA"), (2, "Harbor Seattle", "Seattle", "WA"),
                          (3, "Harbor Buffalo", "Buffalo", "NY"), (4, "Harbor Austin", "Austin", "TX")])
    emp = [(1, "Marta Lund", "CEO", None, None, "2015-03-01")]
    for s in range(1, 5):
        emp.append((len(emp) + 1, f"{FIRST[s * 3]} {LAST[s * 4]}", "Store Manager", 1, s, day(date(2016, 1, 1), date(2019, 12, 31)).isoformat()))
    for s in range(1, 5):
        for k in range(3 + s % 3):
            emp.append((len(emp) + 1, f"{FIRST[(s * 5 + k * 2) % 25]} {LAST[(s * 3 + k * 5) % 20]}", r.choice(["Sales Associate", "Sales Associate", "Senior Sales"]),
                        s + 1, s, day(date(2019, 1, 1), date(2024, 6, 30)).isoformat()))
    insert(con, "emp", emp)
    sellers = {s: [e[0] for e in emp if e[4] == s] for s in range(1, 5)}
    insert(con, "inv", [(s, k, r.choice([0, 0, *range(1, 120)])) for s in range(1, 5) for k in skus if r.random() < 0.75])

    ords, items, pays, ships, rets = [], [], [], [], []
    popular = r.choices(skus[:-2], k=25) + skus[:-2]  # the last two products are never ordered
    for i in range(1, 901):
        cust_id = r.choice([r.randrange(1, 146), r.randrange(1, 40)])  # some customers never order
        chan = r.choices(["web", "store", "phone"], [50, 38, 12])[0]
        store_id = r.randrange(1, 5) if chan != "web" else None
        placed = day(date(2023, 1, 1), date(2025, 6, 30))
        kind = r.choices(["pending", "shipped", "delivered", "cancelled"], [8, 17, 63, 12])[0]
        status = r.choice({"pending": ["pending", "Pending"], "shipped": ["shipped", "Shipped", "SHIPPED"],
                           "delivered": ["delivered", "delivered", "Delivered", "delivered "],
                           "cancelled": ["cancelled", "canceled", "Cancelled"]}[kind])
        ords.append((i, cust_id, r.choice(sellers[store_id]) if store_id else None, store_id, placed.isoformat(), status, chan))
        total = 0.0
        for sku in r.sample(sorted(set(popular)), 1) + r.sample(skus[:-2], r.choice([0, 0, 1, 2, 3])):
            if any(x[1] == i and x[2] == sku for x in items):
                continue
            qty, price = r.choice([1, 1, 2, 3, 5, 10]), round(listed[sku] * r.choice([1, 1, 0.95, 1.05]), 2)
            disc = r.choice([None, None, None, 0, 0.05, 0.1, 0.2])
            items.append((len(items) + 1, i, sku, qty, price, disc))
            total += qty * price * (1 - (disc or 0))
            if kind == "delivered" and r.random() < 0.09:
                rets.append((len(rets) + 1, len(items), r.randrange(1, qty + 1), r.choice(["damaged", "wrong item", "no longer needed", "defective"]),
                             (placed + timedelta(r.randrange(10, 60))).isoformat()))
        cents = round(total * 100)
        if kind != "pending":
            paid = placed + timedelta(r.randrange(0, 3))
            method = r.choice(["card", "card", "ach", "paypal"])
            if r.random() < 0.1:
                pays.append((len(pays) + 1, i, cents, method, "failed", placed.isoformat()))
            parts = [cents // 2, cents - cents // 2] if r.random() < 0.15 else [cents]
            for part in parts:
                pays.append((len(pays) + 1, i, part, method, "refunded" if kind == "cancelled" else "ok", paid.isoformat()))
        if kind in ("shipped", "delivered"):
            left = placed + timedelta(r.randrange(1, 6))
            ships.append((len(ships) + 1, i, r.choice(["UPS", "FedEx", "USPS", "DHL"]), left.isoformat(),
                          (left + timedelta(r.randrange(1, 12))).isoformat() if kind == "delivered" else None))
    for table, rows in (("ord", ords), ("ord_item", items), ("pay", pays), ("ship", ships), ("ret", rets)):
        insert(con, table, rows)
    insert(con, "review", [
        (i, r.randrange(1, 161), r.choice(skus[:-5]), r.choices([1, 2, 3, 4, 5], [8, 10, 17, 35, 30])[0],
         day(date(2023, 2, 1), date(2025, 6, 30)).isoformat()) for i in range(1, 321)
    ])
    con.commit()
    con.close()


def library() -> None:
    r = random.Random(3)
    con = create("library", LIBRARY)
    countries = ["Nigeria", "Japan", "Chile", "Ireland", "Canada", "India"]
    insert(con, "author", [(i, f"{FIRST[-i]} {LAST[i]}", r.choice(countries)) for i in range(1, 16)])
    words = "Salt Harbour Winter Lantern Glass River Orchard Signal Paper Ember North Quiet".split()
    titles = r.sample([f"{a} {b}" for a in words for b in words if a != b], 60)
    insert(con, "book", [(i, t, r.randrange(1, 14), r.choice(["Mystery", "History", "Science", "Poetry", "Fantasy"]), r.randrange(1960, 2025))
                         for i, t in enumerate(titles, 1)])
    insert(con, "member", [(i, f"{FIRST[i % 25]} {LAST[(i * 3) % 20]}", (date(2020, 1, 1) + timedelta(r.randrange(1700))).isoformat()) for i in range(1, 41)])
    loans = []
    for i in range(1, 301):
        out = date(2024, 1, 1) + timedelta(r.randrange(540))
        loans.append((i, r.randrange(1, 56), r.randrange(1, 37), out.isoformat(), None if r.random() < 0.1 else (out + timedelta(r.randrange(2, 45))).isoformat()))
    insert(con, "loan", loans)
    con.commit()
    con.close()


if __name__ == "__main__":
    harbor()
    library()
