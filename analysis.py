"""
Zippto Night Owl — reproducible analysis
Run from the folder containing the supplied CSV/JSON files:
    python analysis.py
Requires: pandas
"""
import json
import pandas as pd

orders = pd.read_csv("orders.csv")
customers = pd.read_csv("customers.csv")
stores = pd.read_csv("stores.csv")
assignment = pd.read_csv("experiment_assignment.csv")
rider_costs = pd.read_csv("cost_rider_by_hour.csv")

# Deduplicate by order_id; the brief asks for duplicate order rows to be removed.
raw_rows = len(orders)
duplicate_rows_removed = int(orders["order_id"].duplicated().sum())
orders = orders.drop_duplicates("order_id", keep="first").copy()

# UTC timestamps end in Z; timestamps without Z are treated as IST.
utc_mask = orders["created_at"].astype(str).str.endswith("Z")
utc_rows_raw = int(pd.read_csv("orders.csv")["created_at"].astype(str).str.endswith("Z").sum())
dt = pd.to_datetime(orders["created_at"].str.replace("Z", "", regex=False), errors="coerce")
dt.loc[utc_mask] = dt.loc[utc_mask] + pd.Timedelta(hours=5, minutes=30)
orders["dt_ist"] = dt

city_map = {
    "bombay": "mumbai", "mumbai": "mumbai",
    "bangalore": "bengaluru", "blr": "bengaluru", "bengaluru": "bengaluru",
    "gurgaon": "gurugram", "gurugram": "gurugram",
    "hyd": "hyderabad", "hyderabad": "hyderabad",
}
orders["city_clean"] = orders["city"].str.strip().str.lower().map(city_map)
orders["night"] = orders["dt_ist"].dt.hour.between(0, 3)
launch = pd.Timestamp("2026-09-28 00:00:00")

delivered = orders[(orders["status"] == "DELIVERED") & (~orders["is_test"])].copy()
since = delivered[delivered["dt_ist"] >= launch].copy()
refunds = orders[(orders["status"] == "REFUNDED") & (~orders["is_test"])].copy()
refunds["base_order_id"] = refunds["order_id"].str.replace(r"-R$", "", regex=True)
base = delivered[["order_id", "city_clean", "dt_ist", "night"]]
refunds = refunds.merge(base, left_on="base_order_id", right_on="order_id",
                        how="left", suffixes=("", "_base"))
refunds_since = refunds[refunds["dt_ist"] >= launch].copy()

# Q1
print("Q1 delivered orders:", len(delivered))

# Q2
net_gmv_city = (since.groupby("city_clean")["gmv"].sum()
                .add(refunds_since.groupby("city_clean")["gmv"].sum(), fill_value=0))
print("Q2 net GMV by city (INR):\n", net_gmv_city.sort_values(ascending=False))

# Q3-Q5
night = since[since["night"]]
day = since[~since["night"]]
print("Q3 night share %:", 100 * len(night) / len(since))
print("Q4 AOV night/day:", night["gmv"].mean(), day["gmv"].mean())
print("Q5 on-time % night/day:",
      100 * (night["delivered_minutes"] <= night["promised_minutes"]).mean(),
      100 * (day["delivered_minutes"] <= day["promised_minutes"]).mean())

# Q6-Q7 contribution margin
with open("cost_sheet.json", encoding="utf-8") as f:
    costs = json.load(f)
rider_map = rider_costs.set_index("hour")["rider_cost_per_order"].to_dict()
since["hour"] = since["dt_ist"].dt.hour
since["rider_cost"] = since["hour"].map(rider_map)
since["net_revenue"] = costs["gross_margin_on_goods"] * (since["gmv"] - since["discount"]) + since["delivery_fee"]
refunds_since["refund_revenue_adjustment"] = costs["gross_margin_on_goods"] * refunds_since["gmv"]
night_store_count = int(stores["night_enabled"].sum())
night_count = since.loc[since["night"], "dt_ist"].dt.date.nunique()
fixed_night_cost = night_store_count * night_count * costs["night_store_cost_per_store_per_night_inr"]

for label, subset, refund_subset, fixed_cost in [
    ("night", night, refunds_since[refunds_since["night"]], fixed_night_cost),
    ("day", day, refunds_since[~refunds_since["night"]], 0),
]:
    revenue = subset["net_revenue"].sum() + refund_subset["refund_revenue_adjustment"].sum()
    variable_cost = subset["rider_cost"].sum() + len(subset) * costs["packaging_cost_per_order"]
    print(f"Q6 {label} contribution margin/order:",
          (revenue - variable_cost - fixed_cost) / len(subset))

# Q7 city-level night contribution margin/order
night_store_by_city = stores[stores["night_enabled"]].groupby("city")["store_id"].count().to_dict()
city_results = {}
for city in sorted(night["city_clean"].dropna().unique()):
    subset = night[night["city_clean"] == city]
    refund_subset = refunds_since[(refunds_since["night"]) & (refunds_since["city_clean"] == city)]
    revenue = subset["net_revenue"].sum() + refund_subset["refund_revenue_adjustment"].sum()
    variable = subset["rider_cost"].sum() + len(subset) * costs["packaging_cost_per_order"]
    store_city = city.title()
    fixed = night_store_by_city.get(store_city, 0) * night_count * costs["night_store_cost_per_store_per_night_inr"]
    city_results[city] = (revenue - variable - fixed) / len(subset)
print("Q7 city night CM/order:", city_results)

# Q8
night_customers = night.groupby("customer_id").size()
print("Q8 night repeat rate %:", 100 * (night_customers >= 2).mean())

# Q9
for label, subset, refund_subset in [
    ("night", night, refunds_since[refunds_since["night"]]),
    ("day", day, refunds_since[~refunds_since["night"]]),
]:
    print(f"Q9 {label} refund rate %:",
          100 * abs(refund_subset["gmv"].sum()) / subset["gmv"].sum())

# Q10-Q11
print("Q10 duplicate order rows removed:", duplicate_rows_removed)
print("Q11 raw UTC timestamp rows:", utc_rows_raw)

# Q12
night_orders_per_customer = night.groupby("customer_id").size().rename("night_orders")
experiment = assignment.merge(night_orders_per_customer, left_on="customer_id",
                              right_index=True, how="left")
experiment["night_orders"] = experiment["night_orders"].fillna(0)
rates = experiment.groupby("experiment_group")["night_orders"].mean()
lift = (rates["free_delivery"] / rates["control"] - 1) * 100
print("Q12 night orders per assigned user:\n", rates)
print("Q12 lift %:", lift)
