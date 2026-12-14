"""
Seed script to populate/refresh curated_opportunities in Supabase from data/curated_opportunities.json.
Usage:
    python scripts/seed_curated_opportunities.py
"""
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.db import sync_curated_opportunities_from_file, get_open_curated_opportunities


def main():
    summary = sync_curated_opportunities_from_file()
    print("Curated Opportunities Seed Summary:", summary)
    open_items = get_open_curated_opportunities(limit=8)
    print(f"Open Now (Top {len(open_items)} upcoming):")
    for idx, item in enumerate(open_items, 1):
        print(f"  {idx}. [{item['type_label']}] {item['name']} | {item['country']} | {item['level_or_stage']} | {item['deadline']} ({item['days_left_label']})")


if __name__ == "__main__":
    main()
