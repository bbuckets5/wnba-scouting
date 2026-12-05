"""Quick look at ESPN's shot coordinates (not part of the report).
Goal: figure out what x and y mean, and where the basket is."""
import re

import numpy as np
import pandas as pd

pbp = pd.read_csv("pbp_2026.csv", low_memory=False)

# 1. Shots only: shooting plays that aren't free throws
shots = pbp[(pbp["SHOOTING"] == True) & (~pbp["TYPE"].str.contains("Free Throw", na=False))].copy()
print(f"Shots (no free throws): {len(shots):,}")

# 2. The text often says the distance: "misses 28-foot three point jumper"
shots["FEET"] = shots["TEXT"].str.extract(r"(\d+)-foot", expand=False).astype(float)
shots["IS_THREE"] = shots["TEXT"].str.contains("three point", case=False, na=False)
print(f"Shots with a distance in the text: {shots['FEET'].notna().sum():,}")
print(f"Shots marked as threes: {shots['IS_THREE'].sum():,}")

# 3. Range of the coordinates
print(f"\nx: min {shots['X'].min()}, max {shots['X'].max()}")
print(f"y: min {shots['Y'].min()}, max {shots['Y'].max()}")
weird = shots[(shots["X"] < 0) | (shots["Y"] < 0) | (shots["X"] > 100) | (shots["Y"] > 100)]
print(f"Shots with odd coordinates (negative or over 100): {len(weird):,}")

# 4. Some examples: text vs coordinates
print("\nExamples:")
for _, s in shots.dropna(subset=["FEET"]).sample(12, random_state=1).iterrows():
    print(f"  x={s['X']:>4}  y={s['Y']:>4}   {s['TEXT'][:70]}")

# 5. Where is the basket? Try spots and see which one makes the
#    coordinate distance match the distance written in the text
known = shots.dropna(subset=["FEET"])
known = known[(known["X"] >= 0) & (known["Y"] >= 0)]
best = None
for bx in np.arange(20, 30.5, 0.5):
    for by in np.arange(-2, 8.5, 0.5):
        dist = np.sqrt((known["X"] - bx) ** 2 + (known["Y"] - by) ** 2)
        err = (dist - known["FEET"]).abs().mean()
        if best is None or err < best[2]:
            best = (bx, by, err)
print(f"\nBest guess for the basket: x={best[0]}, y={best[1]} "
      f"(coordinate distance is off from the text by {best[2]:.1f} ft on average)")

# 6. Threes: how far out are they, by this basket?
shots["CALC_FEET"] = np.sqrt((shots["X"] - best[0]) ** 2 + (shots["Y"] - best[1]) ** 2)
threes = shots[shots["IS_THREE"]]
print(f"Threes: shortest {threes['CALC_FEET'].min():.1f} ft, median {threes['CALC_FEET'].median():.1f} ft")
twos = shots[~shots["IS_THREE"]]
print(f"Twos:   median {twos['CALC_FEET'].median():.1f} ft, longest {twos['CALC_FEET'].max():.1f} ft")
