"""Rank Citi Bike, Yellow Taxi and Uber/Lyft for a trip by predicted travel time.

Needs only pandas, numpy and lightgbm (no Spark), so the app can import it.
It reads the files that notebook 06 saves in the models folder: the 9 model files, model_spec.json,
zone_features.csv and traffic_features.csv, plus mode_limits.json from notebook 07.

    ranker = ModeRanker("models")
    ranker.rank_trip(pu_zone=230, do_zone=132, hour=17, dow=4)

The models only know weekday trips that start between 4 and 7 PM, so hour must be 16, 17 or 18 and
dow 2 to 6 (1 = Sunday ... 7 = Saturday, like Spark's dayofweek).
"""
import json
import os

import lightgbm as lgb
import numpy as np
import pandas as pd

MODES = ["bike", "taxi", "fhv"]
MODE_NAME = {"bike": "Citi Bike", "taxi": "Yellow Taxi", "fhv": "Uber/Lyft"}
WEEKDAYS = [2, 3, 4, 5, 6]
KEYS = ["pu_zone", "do_zone", "hour", "dow"]
TIE_MIN = 1.0            # p50 times within about a minute count as a tie, and the narrower range wins


def rank_modes(pred, tie_min=TIE_MIN):
    """Rank the modes of every trip in `pred` (columns KEYS, mode, p10, p50, p90).

    Fastest is the lowest p50, with p50 rounded to `tie_min` minutes so near ties go to the mode whose
    p10-p90 range is narrower. Adds `width`, `rank` (1 = fastest) and `confidence`, the same for every
    row of a trip:
      clear        the fastest mode's p90 is below the runner-up's p10
      likely       the fastest mode's p90 is below the runner-up's p50
      toss-up      anything closer than that
      only option  just one mode could be predicted
    """
    d = pred.copy()
    d["width"] = d["p90"] - d["p10"]
    d["_bucket"] = (d["p50"] / tie_min).round()
    d = d.sort_values(KEYS + ["_bucket", "width", "mode"]).reset_index(drop=True)
    d["rank"] = d.groupby(KEYS, sort=False).cumcount() + 1

    best = d[d["rank"] == 1].set_index(KEYS)[["p90"]]
    second = d[d["rank"] == 2].set_index(KEYS)[["p10", "p50"]].add_suffix("_2")
    j = best.join(second, how="left")
    conf = np.select([j["p10_2"].isna(), j["p90"] < j["p10_2"], j["p90"] < j["p50_2"]],
                     ["only option", "clear", "likely"], default="toss-up")
    d = d.merge(pd.DataFrame({"confidence": conf}, index=j.index).reset_index(), on=KEYS, how="left")
    return d.drop(columns="_bucket")


def weighted_quantile(values, weights, q):
    order = np.argsort(values)
    v, w = np.asarray(values)[order], np.asarray(weights, dtype=float)[order]
    cum = np.cumsum(w)
    return float(v[np.searchsorted(cum, q * cum[-1])])


def mode_limits(pairs, zones, pct=0.99):
    """How far each mode's training trips go.

    `pairs` has one row per mode and zone pair with its trip count (columns mode, pu_zone, do_zone, count).
    A mode is left out of the ranking for trips longer than its limit, because there is nothing to learn from.
    """
    z = zones.set_index("zone")
    p = pairs[pairs["pu_zone"].isin(z.index) & pairs["do_zone"].isin(z.index)].copy()
    p["dist_mi"] = np.hypot(z.loc[p["pu_zone"], "x_ft"].to_numpy() - z.loc[p["do_zone"], "x_ft"].to_numpy(),
                            z.loc[p["pu_zone"], "y_ft"].to_numpy() - z.loc[p["do_zone"], "y_ft"].to_numpy()) / 5280
    return {m: round(weighted_quantile(g["dist_mi"], g["count"], pct), 2) for m, g in p.groupby("mode")}


def all_queries(zones, hours, dows):
    """Every origin and destination zone for each hour and weekday."""
    z = pd.DataFrame({"zone": sorted(set(int(v) for v in zones))})
    pairs = z.rename(columns={"zone": "pu_zone"}).merge(z.rename(columns={"zone": "do_zone"}), how="cross")
    when = pd.DataFrame([(h, d) for h in hours for d in dows], columns=["hour", "dow"])
    return pairs.merge(when, how="cross")


class ModeRanker:
    def __init__(self, model_dir, tie_min=TIE_MIN):
        self.dir = model_dir
        self.tie_min = tie_min
        with open(f"{model_dir}/model_spec.json") as f:
            self.spec = json.load(f)
        self.zones = pd.read_csv(f"{model_dir}/zone_features.csv")
        self.traffic = pd.read_csv(f"{model_dir}/traffic_features.csv")
        self.limits = {}
        if os.path.exists(f"{model_dir}/mode_limits.json"):
            with open(f"{model_dir}/mode_limits.json") as f:
                self.limits = json.load(f)
        self.models = {}
        for mode in MODES:
            for q in self.spec["quantiles"]:
                path = f"{model_dir}/{mode}_q{round(q * 100)}.txt"
                if os.path.exists(path):
                    with open(path) as f:
                        self.models[(mode, q)] = lgb.Booster(model_str=f.read())
        self.modes = [m for m in MODES if all((m, q) in self.models for q in self.spec["quantiles"])]
        if not self.modes:
            raise FileNotFoundError(f"no models found in {model_dir}")
        self._pu = self.zones.rename(columns={"zone": "pu_zone", "borough": "pu_b", "x_ft": "pu_x", "y_ft": "pu_y"})
        self._do = self.zones.rename(columns={"zone": "do_zone", "borough": "do_b", "x_ft": "do_x", "y_ft": "do_y"})
        self._tpu = self.traffic.rename(columns={"zone": "pu_zone", "traffic": "pu_traffic"})
        self._tdo = self.traffic.rename(columns={"zone": "do_zone", "traffic": "do_traffic"})

    def _check(self, queries):
        q = queries[KEYS].reset_index(drop=True).astype(int)
        known = set(self.spec["zone_categories"])
        bad = sorted((set(q["pu_zone"]) | set(q["do_zone"])) - known)
        if bad:
            raise ValueError(f"unknown taxi zone ids: {bad[:5]}")
        if not q["hour"].isin(self.spec["hours"]).all():
            raise ValueError(f"hour must be one of {self.spec['hours']} (the models only know 4-7 PM)")
        if not q["dow"].isin(WEEKDAYS).all():
            raise ValueError("dow must be 2-6 (Monday to Friday, 1 = Sunday)")
        return q

    def features(self, q):
        # Same features as notebook 06's build_features
        X = (q.merge(self._pu, on="pu_zone", how="left").merge(self._do, on="do_zone", how="left")
              .merge(self._tpu, on=["pu_zone", "hour"], how="left").merge(self._tdo, on=["do_zone", "hour"], how="left"))
        X["dist_mi"] = np.hypot(X.pu_x - X.do_x, X.pu_y - X.do_y) / 5280
        X["same_zone"] = (X.pu_zone == X.do_zone).astype(int)
        for c in ("pu_zone", "do_zone"):
            X[c] = pd.Categorical(X[c], categories=self.spec["zone_categories"])
        for c in ("pu_b", "do_b"):
            X[c] = pd.Categorical(X[c], categories=self.spec["borough_categories"])
        return X

    def predict_many(self, queries, apply_limits=True):
        # p10, p50 and p90 minutes for every mode and every trip (columns KEYS, mode, p10, p50, p90, dist_mi)
        q = self._check(queries)
        X = self.features(q)
        feats = X[self.spec["features"]]
        out = []
        for mode in self.modes:
            p = np.column_stack([self.models[(mode, qt)].predict(feats) for qt in self.spec["quantiles"]])
            if self.spec["log_target"]:
                p = np.expm1(p)
            p = np.clip(np.sort(p, axis=1), 0, None)           # a lower quantile never ends up above a higher one
            d = q.copy()
            d["mode"] = mode
            d["p10"], d["p50"], d["p90"] = p[:, 0], p[:, 1], p[:, 2]
            d["dist_mi"] = X["dist_mi"].to_numpy()
            if apply_limits and mode in self.limits:
                d = d[d["dist_mi"] <= self.limits[mode]]
            out.append(d)
        return pd.concat(out, ignore_index=True)

    def rank_table(self, queries, apply_limits=True):
        # predict_many plus rank_modes, sorted by trip and rank
        return rank_modes(self.predict_many(queries, apply_limits), self.tie_min)

    def rank_trip(self, pu_zone, do_zone, hour, dow, apply_limits=True):
        # One trip: a row per mode, fastest first, with p10 / p50 / p90 minutes
        q = pd.DataFrame({"pu_zone": [pu_zone], "do_zone": [do_zone], "hour": [hour], "dow": [dow]})
        r = self.rank_table(q, apply_limits).drop(columns=KEYS)
        r[["p10", "p50", "p90", "width", "dist_mi"]] = r[["p10", "p50", "p90", "width", "dist_mi"]].round(1)
        return r.reset_index(drop=True)


def describe(ranked):
    # One sentence for the table that rank_trip returns
    best = ranked.iloc[0]
    s = f"{MODE_NAME[best['mode']]} is predicted fastest: about {best['p50']:.0f} min (usually {best['p10']:.0f}-{best['p90']:.0f})."
    if len(ranked) > 1:
        nxt = ranked.iloc[1]
        how = {"clear": "clearly faster than", "likely": "likely faster than", "toss-up": "close to"}[best["confidence"]]
        s += f" That is {how} {MODE_NAME[nxt['mode']]} (about {nxt['p50']:.0f} min)."
    return s
