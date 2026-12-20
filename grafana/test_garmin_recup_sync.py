#!/usr/bin/env python3
"""Tests de `garmin_recup_sync.py`. Bibliothèque standard seule, comme lui.

    cd grafana && python3 -m unittest test_garmin_recup_sync -v

La mise en forme d'une nuit et la fusion du journal sont testées : le reste du
script parle à Garmin Connect par le réseau. Le risque est ici — une nuit sans
montre que Garmin rend pleine de None, et un journal qui n'est pas réécrit en
entier, donc qui peut garder ce qu'il ne faut plus.
"""

import unittest
from datetime import date

import garmin_recup_sync as sync


def night(hrv=46.0, resting=56, seconds=34980, score=89):
    return {
        "avgOvernightHrv": hrv,
        "restingHeartRate": resting,
        "dailySleepDTO": {
            "sleepTimeSeconds": seconds,
            "sleepScores": {"overall": {"value": score}} if score is not None else None,
        },
    }


def metrics(vo2max=51.8):
    return [{"generic": {"vo2MaxPreciseValue": vo2max, "vo2MaxValue": round(vo2max)}}]


class JournalRow(unittest.TestCase):
    def test_a_night_lands_in_the_journal_order(self):
        row = sync.csv_row("2026-12-19", night(), metrics())

        self.assertEqual(row, ["2026-12-19", "46", "56", "9.72", "89", "51.8"])

    def test_a_day_without_a_run_has_no_vo2max(self):
        # Garmin ne réestime le VO2max que les jours de sortie : la liste est
        # vide les autres jours, et un 0 ferait plonger la courbe.
        row = sync.csv_row("2026-12-19", night(), [])

        self.assertEqual(row[5], "")

    def test_a_night_without_the_watch_leaves_no_line(self):
        # Garmin rend alors la nuit entière en None. Sans rien de mesuré, la
        # journée n'existe pas dans le journal.
        empty = night(hrv=None, resting=None, seconds=None, score=None)

        self.assertIsNone(sync.csv_row("2026-11-08", empty, []))
        self.assertIsNone(sync.csv_row("2026-11-08", None, None))

    def test_what_the_watch_did_not_measure_stays_empty(self):
        # Montre portée le jour mais pas la nuit : une FC de repos, rien d'autre.
        row = sync.csv_row("2026-11-15", night(hrv=None, seconds=0, score=None), [])

        self.assertEqual(row, ["2026-11-15", "", "56", "", "", ""])


class Journal(unittest.TestCase):
    def test_a_reread_day_takes_what_garmin_says_today(self):
        rows = sync.merge(
            [["2026-12-18", "40", "58", "6.00", "70", ""]],
            [["2026-12-18", "41", "58", "6.50", "74", ""]],
            {"2026-12-18"},
        )

        self.assertEqual(rows, [["2026-12-18", "41", "58", "6.50", "74", ""]])

    def test_a_day_left_alone_is_kept(self):
        rows = sync.merge(
            [["2026-09-01", "44", "53", "7.50", "80", "52.1"]],
            [["2026-12-18", "41", "58", "6.50", "74", ""]],
            {"2026-12-18"},
        )

        self.assertEqual([row[0] for row in rows], ["2026-09-01", "2026-12-18"])

    def test_a_reread_day_garmin_no_longer_measures_disappears(self):
        # Le journal n'est pas réécrit en entier : sans cette règle, une nuit
        # retirée dans Connect resterait ici pour toujours.
        rows = sync.merge([["2026-12-18", "40", "58", "6.00", "70", ""]], [], {"2026-12-18"})

        self.assertEqual(rows, [])


class DaysToRead(unittest.TestCase):
    def test_the_first_pass_goes_back_by_the_depth(self):
        days = sync.days_to_read([], date(2026, 12, 20), None, depth=3, reread=7)

        self.assertEqual(days, ["2026-12-17", "2026-12-18", "2026-12-19", "2026-12-20"])

    def test_a_later_pass_rereads_the_last_days_and_fills_up_to_today(self):
        # Une nuit se corrige encore le lendemain, et la montre a pu se
        # synchroniser en retard : on relit un peu avant la dernière ligne.
        existing = [["2026-12-15", "40", "58", "6.00", "70", ""]]

        days = sync.days_to_read(existing, date(2026, 12, 17), None, depth=200, reread=2)

        self.assertEqual(days, ["2026-12-13", "2026-12-14", "2026-12-15",
                                "2026-12-16", "2026-12-17"])

    def test_an_explicit_start_wins(self):
        existing = [["2026-12-15", "40", "58", "6.00", "70", ""]]

        days = sync.days_to_read(existing, date(2026, 12, 17), date(2026, 12, 16),
                                 depth=200, reread=7)

        self.assertEqual(days, ["2026-12-16", "2026-12-17"])


if __name__ == "__main__":
    unittest.main()
