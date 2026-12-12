#!/usr/bin/env python3
"""Compare le cout du Pass Classique (Les Arcs/Peisey-Vallandry) et du forfait
Ski a la Carte pour une famille, sur la base d'un fichier de configuration et
d'un fichier de prix "a la carte" journaliers.

Usage:
    python ski_calc.py [config.json]
"""
import json
import sys
from datetime import date
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent


def load_config(path: Path) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def resolve_date(day_month: str, rollover_month: int, start_year: int) -> date:
    """Convertit 'jj mm' (format du fichier prix-a-carte.txt) en date reelle."""
    day, month = (int(x) for x in day_month.split())
    year = start_year if month >= rollover_month else start_year + 1
    return date(year, month, day)


def parse_a_la_carte_prices(path: Path, rollover_month: int, start_year: int):
    """Retourne {nom_personne: {date: prix}} depuis le fichier tabule."""
    lines = [l.rstrip("\n") for l in open(path, encoding="utf-8") if l.strip()]
    header = lines[0].split("\t")
    names = [n.strip() for n in header[1:]]
    prices = {name: {} for name in names}
    for line in lines[1:]:
        cols = line.split("\t")
        d = resolve_date(cols[0].strip(), rollover_month, start_year)
        for name, value in zip(names, cols[1:]):
            value = value.strip()
            if value in ("", "-", "x", "X"):  # jour non skie
                continue
            prices[name][d] = float(value)
    return prices


# ---------------------------------------------------------------------------
# Pass Classique
# ---------------------------------------------------------------------------

def age_band(age: int, reduced_ranges) -> str:
    for lo, hi in reduced_ranges:
        if lo <= age <= hi:
            return "reduced"
    return "full"


def md_in_range(d: date, start_md: str, end_md: str) -> bool:
    """Compare jour/mois de d a un intervalle 'mm-jj' independant de l'annee."""
    def key(md_or_date):
        if isinstance(md_or_date, date):
            return (md_or_date.month, md_or_date.day)
        m, dd = md_or_date.split("-")
        return (int(m), int(dd))

    return key(start_md) <= key(d) <= key(end_md)


def classique_period_cost(cfg: dict, period: dict, family: list) -> dict:
    classique = cfg["classique"]
    start = date.fromisoformat(period["start"])
    end = date.fromisoformat(period["end"])
    n_days = (end - start).days + 1

    tariffs = classique["tariffs_by_days"].get(str(n_days))
    if tariffs is None:
        raise ValueError(f"Pas de tarif Pass Classique pour {n_days} jours")

    discount_pct = 0
    if md_in_range(start, classique["early_season"]["start"], classique["early_season"]["end"]) or \
       md_in_range(end, classique["early_season"]["start"], classique["early_season"]["end"]):
        discount_pct = classique["early_late_season_discount_pct"]
    if md_in_range(start, classique["late_season"]["start"], classique["late_season"]["end"]) or \
       md_in_range(end, classique["late_season"]["start"], classique["late_season"]["end"]):
        discount_pct = classique["early_late_season_discount_pct"]

    per_person = []
    for person in family:
        band = age_band(person["age"], classique["reduced_age_ranges"])
        price = tariffs[band] * (1 - discount_pct / 100)
        per_person.append({"name": person["name"], "band": band, "price": price})

    # Pack famille : >= min_people, >= N adultes 13-74 ET >= N enfants 5-17
    n_people = len(family)
    n_adults_13_74 = sum(1 for p in family if 13 <= p["age"] <= 74)
    n_kids_5_17 = sum(1 for p in family if 5 <= p["age"] <= 17)

    pack_name = "aucun"
    pack_discount_per_person = 0

    famille = classique["pack_famille"]
    tribu = classique["pack_tribu"]

    famille_ok = (
        n_days >= famille["min_days"]
        and n_people >= famille["min_people"]
        and n_adults_13_74 >= famille["min_adults_13_74"]
        and n_kids_5_17 >= famille["min_kids_5_17"]
    )
    tribu_ok = n_days >= tribu["min_days"] and n_people >= tribu["min_people"]

    # On prend le pack le plus avantageux parmi ceux eligibles.
    if famille_ok and famille["discount_per_person"] >= tribu["discount_per_person"]:
        pack_name, pack_discount_per_person = "famille", famille["discount_per_person"]
    elif tribu_ok:
        pack_name, pack_discount_per_person = "tribu", tribu["discount_per_person"]
    elif famille_ok:
        pack_name, pack_discount_per_person = "famille", famille["discount_per_person"]

    for p in per_person:
        p["pack_discount"] = pack_discount_per_person
        p["total"] = p["price"] - pack_discount_per_person

    total = sum(p["total"] for p in per_person)
    return {
        "period": period["name"],
        "n_days": n_days,
        "discount_pct": discount_pct,
        "pack": pack_name,
        "per_person": per_person,
        "total": total,
    }


def compute_classique(cfg: dict) -> dict:
    results = [classique_period_cost(cfg, p, cfg["family"]) for p in cfg["classique"]["ski_periods"]]
    total = sum(r["total"] for r in results)
    return {"periods": results, "total": total}


# ---------------------------------------------------------------------------
# Ski a la Carte
# ---------------------------------------------------------------------------

def compute_a_la_carte(cfg: dict) -> dict:
    alc = cfg["a_la_carte"]
    prices_path = BASE_DIR / alc["prices_file"]
    daily_prices = parse_a_la_carte_prices(
        prices_path, cfg["season_rollover_month"], cfg["season_start_year"]
    )

    has_adult_or_senior = any(p["age"] >= 18 for p in cfg["family"])

    per_person = []
    for person in cfg["family"]:
        name = person["name"]
        age = person["age"]
        days = daily_prices.get(name, {})
        consumption = sum(days.values())
        n_days_skied = len(days)

        fee_cfg = alc["membership_fee"]
        if age >= 65:
            membership_fee = fee_cfg["senior_65_plus"]
        elif age >= 18:
            membership_fee = fee_cfg["adult_18_64"]
        elif fee_cfg["child_under_18_free_if_adult_or_senior_on_account"] and has_adult_or_senior:
            membership_fee = 0
        else:
            membership_fee = fee_cfg["adult_18_64"]

        loyalty = alc["loyalty"]
        points = int(consumption) * loyalty["points_per_euro_spent"]
        n_rewards = points // loyalty["points_threshold"]
        reward_eur = n_rewards * loyalty["reward_eur"] if loyalty["per_person"] else 0

        total = consumption + membership_fee - reward_eur
        per_person.append({
            "name": name,
            "n_days_skied": n_days_skied,
            "consumption": consumption,
            "membership_fee": membership_fee,
            "loyalty_points": points,
            "loyalty_reward": reward_eur,
            "total": total,
        })

    total = sum(p["total"] for p in per_person)
    return {"per_person": per_person, "total": total}


# ---------------------------------------------------------------------------
# Affichage
# ---------------------------------------------------------------------------

def print_report(cfg: dict, classique: dict, a_la_carte: dict) -> None:
    print("=== Pass Classique (Les Arcs / Peisey-Vallandry) ===")
    for r in classique["periods"]:
        print(f"\n-- {r['period']} ({r['n_days']} jours consecutifs) "
              f"[reduction saison: {r['discount_pct']}%, pack applique: {r['pack']}]")
        for p in r["per_person"]:
            print(f"   {p['name']:<8} tarif {p['band']:<8} "
                  f"prix {p['price']:.2f} EUR - pack {p['pack_discount']:.2f} EUR "
                  f"= {p['total']:.2f} EUR")
        print(f"   Sous-total periode: {r['total']:.2f} EUR")
    print(f"\nTOTAL PASS CLASSIQUE: {classique['total']:.2f} EUR\n")

    print("=== Ski a la Carte ===")
    for p in a_la_carte["per_person"]:
        print(f"   {p['name']:<8} {p['n_days_skied']} jours skies, "
              f"consommation {p['consumption']:.2f} EUR, "
              f"adhesion {p['membership_fee']:.2f} EUR, "
              f"fidelite {p['loyalty_points']} pts -> -{p['loyalty_reward']:.2f} EUR "
              f"=> total {p['total']:.2f} EUR")
    print(f"\nTOTAL SKI A LA CARTE: {a_la_carte['total']:.2f} EUR\n")

    diff = a_la_carte["total"] - classique["total"]
    if diff > 0:
        print(f"=> Pass Classique moins cher de {diff:.2f} EUR")
    elif diff < 0:
        print(f"=> Ski a la Carte moins cher de {-diff:.2f} EUR")
    else:
        print("=> Les deux options coutent le meme prix")


def main():
    config_path = Path(sys.argv[1]) if len(sys.argv) > 1 else BASE_DIR / "config.json"
    cfg = load_config(config_path)

    classique = compute_classique(cfg)
    a_la_carte = compute_a_la_carte(cfg)

    print_report(cfg, classique, a_la_carte)


if __name__ == "__main__":
    main()
