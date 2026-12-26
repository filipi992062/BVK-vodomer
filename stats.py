"""Výpočty statistik spotřeby z denních a měsíčních dat portálu BVK (bez závislosti na HA)."""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any


def prev_month(year: int, month: int) -> tuple[int, int]:
    """Předchozí měsíc jako (rok, měsíc)."""
    return (year - 1, 12) if month == 1 else (year, month - 1)


def add_months(year: int, month: int, delta: int) -> tuple[int, int]:
    """Posun o delta měsíců (může být záporný)."""
    idx = year * 12 + (month - 1) + delta
    return idx // 12, idx % 12 + 1


def months_range(start: tuple[int, int], end: tuple[int, int]) -> list[tuple[int, int]]:
    """Seznam měsíců od start do end včetně."""
    out: list[tuple[int, int]] = []
    cur = start
    while cur <= end:
        out.append(cur)
        cur = add_months(cur[0], cur[1], 1)
    return out


def _m3(liters: float) -> float:
    return round(liters / 1000.0, 3)


def _sum_range(daily: dict[date, int], start: date, end: date) -> tuple[int, int]:
    """Součet litrů a počet dní s daty v intervalu <start, end>."""
    total = 0
    days = 0
    for d, liters in daily.items():
        if start <= d <= end:
            total += liters
            days += 1
    return total, days


def compute_stats(
    daily: dict[date, int],
    monthly: dict[tuple[int, int], float],
    today: date,
) -> dict[str, Any]:
    """Statistiky k datu `today` (místní datum HA).

    daily   – {datum: litry} (aspoň aktuální a předchozí měsíc)
    monthly – {(rok, měsíc): m³} z měsíčního přehledu portálu (minulý + letošní rok)
    Dny bez dat (např. dnešek před večerním odečtem) se do součtů nepočítají.
    """
    out: dict[str, Any] = {}
    last_day = max(daily) if daily else None
    out["last_day"] = last_day.isoformat() if last_day else None
    out["last_day_l"] = daily[last_day] if last_day else None

    # --- Týden (kalendářní, pondělí–neděle) ---
    week_start = today - timedelta(days=today.weekday())
    this_week_l, this_week_days = _sum_range(daily, week_start, today)
    lw_start = week_start - timedelta(days=7)
    lw_l, lw_days = _sum_range(daily, lw_start, week_start - timedelta(days=1))
    out["week_start"] = week_start.isoformat()
    out["week_m3"] = _m3(this_week_l)
    out["week_days"] = this_week_days
    out["last_week_m3"] = _m3(lw_l) if lw_days else None
    out["last_week_complete"] = lw_days == 7

    # --- Klouzavá okna končící posledním dnem s daty ---
    for n in (7, 30):
        if last_day:
            total, days = _sum_range(daily, last_day - timedelta(days=n - 1), last_day)
            out[f"last{n}_m3"] = _m3(total) if days else None
            out[f"avg{n}_l"] = round(total / days) if days else None
            out[f"last{n}_days"] = days
        else:
            out[f"last{n}_m3"] = out[f"avg{n}_l"] = None
            out[f"last{n}_days"] = 0

    # --- Měsíc ---
    cy, cm = today.year, today.month
    py, pm = prev_month(cy, cm)
    cur_days = {d: v for d, v in daily.items() if (d.year, d.month) == (cy, cm) and d <= today}
    mtd_l = sum(cur_days.values())
    out["month_start"] = date(cy, cm, 1).isoformat()
    out["month_m3"] = _m3(mtd_l)
    out["month_days"] = len(cur_days)
    out["avg_month_l"] = round(mtd_l / len(cur_days)) if cur_days else None

    prev_days = {d: v for d, v in daily.items() if (d.year, d.month) == (py, pm)}
    if (py, pm) in monthly:
        out["prev_month_m3"] = round(monthly[(py, pm)], 3)
    elif prev_days:
        out["prev_month_m3"] = _m3(sum(prev_days.values()))
    else:
        out["prev_month_m3"] = None

    # Porovnání: tento měsíc do posledního dne s daty vs. stejné dny minulého měsíce
    if cur_days and prev_days:
        upto = max(cur_days).day
        same_l = sum(v for d, v in prev_days.items() if d.day <= upto)
        out["compare_days"] = upto
        out["prev_month_same_period_m3"] = _m3(same_l)
        out["compare_diff_m3"] = _m3(mtd_l - same_l)
        # "+ 0.0" převede -0.0 na 0.0
        out["compare_pct"] = round((mtd_l - same_l) / same_l * 100, 1) + 0.0 if same_l > 0 else None
    else:
        out["compare_days"] = 0
        out["prev_month_same_period_m3"] = None
        out["compare_diff_m3"] = None
        out["compare_pct"] = None

    # --- Rok (z měsíčního přehledu; záložně z denních dat) ---
    year_months = {m: v for (y, m), v in monthly.items() if y == cy}
    if year_months:
        out["year_m3"] = round(sum(year_months.values()), 3)
        out["year_source"] = "měsíční přehled"
    else:
        out["year_m3"] = _m3(sum(v for d, v in daily.items() if d.year == cy))
        out["year_source"] = "denní data"
    out["year_months"] = {f"{cy}-{m:02d}": round(v, 3) for m, v in sorted(year_months.items())}
    prev_year = {m: v for (y, m), v in monthly.items() if y == cy - 1}
    out["prev_year_m3"] = round(sum(prev_year.values()), 3) if prev_year else None
    out["prev_year_months_count"] = len(prev_year)
    out["year_start"] = date(cy, 1, 1).isoformat()
    return out
