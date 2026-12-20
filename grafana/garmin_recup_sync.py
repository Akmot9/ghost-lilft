#!/usr/bin/env python3
"""Tire la récupération mesurée par la montre dans `garmin/recuperation.csv`.

    ~/.local/share/pipx/venvs/garmin-mcp/bin/python garmin_recup_sync.py
    docker compose up -d

Le chargeur (`import_exports.py --recup-garmin`) verse ensuite ce CSV dans la
table `garmin_recovery` à chaque démarrage.

Une ligne par nuit portée : `date,vfc_ms,fc_repos,sommeil_h,sommeil_score,vo2max`.
La date est celle du réveil, comme dans Garmin Connect. Ce que la montre n'a
pas mesuré reste vide — une nuit sans montre ne fait pas une VFC nulle, et le
VO2max n'est réestimé que les jours de sortie. Un jour où rien n'a été mesuré
n'a pas de ligne.

Contrairement aux pesées et au cardio, ce journal n'est **pas** réécrit en
entier : Garmin ne rend la nuit qu'un jour à la fois, et relire deux ans à
chaque passage prendrait des minutes pour rien. Le script garde les lignes
déjà là, relit les derniers jours (`--relire`, une nuit se corrige encore le
lendemain) et comble jusqu'à aujourd'hui. Le premier passage remonte de
`--profondeur` jours ; `--depuis` force un point de départ.

Comme `garmin_sync.py`, il s'appuie sur `garminconnect` et sur les jetons de
`~/.garminconnect` posés par `garmin-mcp-auth` — pas de mot de passe ici.
"""

from __future__ import annotations

import argparse
import csv
import os
import sys
from datetime import date, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_OUTPUT = os.path.join(HERE, "garmin", "recuperation.csv")
TOKENS = "~/.garminconnect"
COLUMNS = ["date", "vfc_ms", "fc_repos", "sommeil_h", "sommeil_score", "vo2max"]


def measured(value: object) -> bool:
    """Garmin met None ou 0 quand la montre n'a pas mesuré : ce n'est pas une valeur."""
    return value not in (None, "") and float(value) > 0


def as_round(value: object) -> str:
    return f"{round(float(value))}" if measured(value) else ""


def as_hours(seconds: object) -> str:
    return f"{float(seconds) / 3600:.2f}" if measured(seconds) else ""


def as_tenth(value: object) -> str:
    return f"{float(value):.1f}" if measured(value) else ""


def vo2max_of(metrics: object) -> object:
    """Le VO2max du jour, ou None : Garmin rend une liste vide hors jour de sortie."""
    if not metrics:
        return None
    generic = (metrics[0] or {}).get("generic") or {}
    return generic.get("vo2MaxPreciseValue") or generic.get("vo2MaxValue")


def csv_row(day: str, sleep: dict | None, metrics: object) -> list[str] | None:
    """Une journée, telle qu'elle entre dans le journal — ou None si rien n'a été mesuré."""
    sleep = sleep or {}
    night = sleep.get("dailySleepDTO") or {}
    score = ((night.get("sleepScores") or {}).get("overall") or {}).get("value")
    row = [
        day,
        as_round(sleep.get("avgOvernightHrv")),
        as_round(sleep.get("restingHeartRate")),
        as_hours(night.get("sleepTimeSeconds")),
        as_round(score),
        as_tenth(vo2max_of(metrics)),
    ]
    return row if any(row[1:]) else None


def merge(existing: list[list[str]], fresh: list[list[str]], reread: set[str]) -> list[list[str]]:
    """Le journal après un passage, du plus ancien au plus récent.

    Un jour relu prend ce que Garmin dit aujourd'hui — y compris rien : s'il ne
    rend plus de mesure, la ligne disparaît plutôt que de garder un chiffre que
    Connect n'affiche plus. Un jour non relu reste tel quel."""
    kept = {row[0]: row for row in existing if row[0] not in reread}
    kept.update({row[0]: row for row in fresh})
    return [kept[day] for day in sorted(kept)]


def days_to_read(existing: list[list[str]], today: date, since: date | None,
                 depth: int, reread: int) -> list[str]:
    """Les jours à demander à Garmin, du plus ancien au plus récent."""
    if since is None:
        if existing:
            last = date.fromisoformat(max(row[0] for row in existing))
            since = min(last, today) - timedelta(days=reread)
        else:
            since = today - timedelta(days=depth)
    return [(since + timedelta(days=n)).isoformat() for n in range((today - since).days + 1)]


def read_journal(path: str) -> list[list[str]]:
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8", newline="") as handle:
        reader = csv.reader(handle)
        header = next(reader, None)
        if header != COLUMNS:
            print(f"erreur : {path} : l'en-tête attendu est {','.join(COLUMNS)}", file=sys.stderr)
            sys.exit(1)
        return [row for row in reader if row]


def connect():
    """Ouvre la session Garmin.

    L'import est ici, pas en tête de fichier : la mise en forme du journal se
    teste avec le Python système, qui n'a pas `garminconnect`."""
    try:
        from garminconnect import Garmin
    except ImportError:
        print(
            "erreur : `garminconnect` introuvable — lance ce script avec le Python du "
            "serveur MCP : ~/.local/share/pipx/venvs/garmin-mcp/bin/python "
            "garmin_recup_sync.py",
            file=sys.stderr,
        )
        sys.exit(1)
    client = Garmin()
    client.login(TOKENS)
    return client


def main() -> None:
    parser = argparse.ArgumentParser(description="Tire la récupération Garmin dans un CSV.")
    parser.add_argument("--depuis", default=None, help="premier jour à relire (AAAA-MM-JJ)")
    parser.add_argument("--profondeur", type=int, default=200,
                        help="jours remontés au premier passage (défaut : 200)")
    parser.add_argument("--relire", type=int, default=7,
                        help="jours relus avant la dernière ligne (défaut : 7)")
    parser.add_argument("--sortie", default=DEFAULT_OUTPUT, help=f"CSV à écrire (défaut : {DEFAULT_OUTPUT})")
    args = parser.parse_args()

    existing = read_journal(args.sortie)
    since = date.fromisoformat(args.depuis) if args.depuis else None
    days = days_to_read(existing, date.today(), since, args.profondeur, args.relire)

    client = connect()
    fresh = []
    for day in days:
        row = csv_row(day, client.get_sleep_data(day), client.get_max_metrics(day))
        if row:
            fresh.append(row)
    rows = merge(existing, fresh, set(days))

    os.makedirs(os.path.dirname(args.sortie), exist_ok=True)
    temporary = f"{args.sortie}.tmp"
    with open(temporary, "w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(COLUMNS)
        writer.writerows(rows)
    os.replace(temporary, args.sortie)

    span = f"du {rows[0][0]} au {rows[-1][0]}" if rows else "aucune"
    print(f"{args.sortie} : {len(rows)} jour(s) de récupération, {span} "
          f"({len(days)} relu(s))")


if __name__ == "__main__":
    main()
