"""
Stage 3 -- Reconcile.

For every show with a usable TMDB id, fetches TMDB's season/episode
structure and compares it against the export's watched (season, episode)
pairs. Shows whose numbering lines up exactly are "clean" and get an
identity mapping written straight through. Shows that don't line up
(anime split-cours, absolute-vs-seasonal numbering, specials, etc.) are
written to a human-readable review file with a diagnostic -- never a
guessed mapping -- for the user to fill in and approve before Stage 4.

Also resolves the multi-TVDB-id-for-one-show cases surfaced in Stage 1
(Prison Break, Danganronpa 3): shows whose export names are identical
once punctuation/whitespace is stripped are proposed as merge groups,
with member tvdb ids' watch events unioned under one canonical tmdb id.
This is a proposal (written to merge_groups.md), never applied silently.

Depends on:
  import/intermediate/resolution_map.csv   (Stage 2 -- may be hand-edited
                                             to fill in tmdb_id for
                                             previously-failed shows)
  import/intermediate/shows_raw.csv        (Stage 1)
  import/intermediate/watch_events_episodes.csv (Stage 1)

Produces:
  import/intermediate/merge_groups.md
  import/intermediate/episode_mapping_clean.csv
  import/intermediate/episode_mapping_review.csv
  import/intermediate/show_metadata.csv     (TMDB details for loadable shows)
  import/intermediate/stage3_summary.md
"""
import json
import os
import re
import sys
import time
from pathlib import Path

import pandas as pd
import requests

sys.path.insert(0, str(Path(__file__).parent))

RAW = Path(__file__).parent / "raw"
INTER = Path(__file__).parent / "intermediate"
CACHE_TV = Path(__file__).parent / "cache" / "tmdb_tv"
CACHE_SEASON = Path(__file__).parent / "cache" / "tmdb_season"
CACHE_TV.mkdir(parents=True, exist_ok=True)
CACHE_SEASON.mkdir(parents=True, exist_ok=True)

TMDB_BASE = "https://api.themoviedb.org/3"
REQUEST_DELAY_SEC = 0.03
ALNUM_RE = re.compile(r"[^a-z0-9]+")


def log(msg):
    print(f"[stage3] {msg}")


def load_env():
    env_path = Path(__file__).parent.parent / ".env"
    if env_path.exists():
        for line in env_path.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())


def normalize_name(name):
    if pd.isna(name):
        return None
    return ALNUM_RE.sub("", str(name).lower())


def get_json(session, api_key, url, cache_file, params=None):
    if cache_file.exists():
        return json.loads(cache_file.read_text())
    p = {"api_key": api_key}
    if params:
        p.update(params)
    backoff = 1.0
    for attempt in range(6):
        resp = session.get(url, params=p, timeout=15)
        if resp.status_code == 200:
            data = resp.json()
            cache_file.write_text(json.dumps(data))
            time.sleep(REQUEST_DELAY_SEC)
            return data
        if resp.status_code == 429 or resp.status_code >= 500:
            wait = float(resp.headers.get("Retry-After", backoff))
            time.sleep(wait)
            backoff *= 2
            continue
        data = {"error": True, "status_code": resp.status_code}
        cache_file.write_text(json.dumps(data))
        return data
    data = {"error": True, "status_code": "exhausted_retries"}
    cache_file.write_text(json.dumps(data))
    return data


def load_manual_overrides():
    """Manual decisions from a prior human-review pass, kept in files separate
    from Stage 2's auto-generated resolution_map.csv so they survive re-runs
    of Stage 2 (which regenerates that file from scratch against live TMDB
    data / cache each time)."""
    path = Path(__file__).parent / "manual_overrides.csv"
    if not path.exists():
        return pd.DataFrame(columns=["tvdb_show_id", "decision", "tmdb_id", "merge_into_tvdb_id", "note"])
    return pd.read_csv(path)


def load_manual_episode_overrides():
    path = Path(__file__).parent / "manual_episode_overrides.csv"
    if not path.exists():
        return pd.DataFrame(columns=["tvdb_show_id", "export_season", "export_episode",
                                      "override_season", "override_episode", "note"])
    return pd.read_csv(path)


def apply_manual_overrides(resolution_map, overrides):
    """Returns (patched_resolution_map, dropped_tvdb_ids, extra_merge_pairs)."""
    resolution_map = resolution_map.copy()
    dropped = set()
    extra_merge_pairs = []  # (member_tvdb_id, canonical_tvdb_id)

    for _, row in overrides.iterrows():
        tvdb_id = row["tvdb_show_id"]
        if row["decision"] == "resolve":
            mask = resolution_map["tvdb_show_id"] == tvdb_id
            resolution_map.loc[mask, "tmdb_id"] = row["tmdb_id"]
            resolution_map.loc[mask, "status"] = "resolved"
        elif row["decision"] == "drop":
            dropped.add(tvdb_id)
        elif row["decision"] == "merge_into":
            extra_merge_pairs.append((tvdb_id, row["merge_into_tvdb_id"]))
        else:
            log(f"WARNING: unknown manual override decision '{row['decision']}' for "
                f"tvdb_id={tvdb_id}, ignoring")

    return resolution_map, dropped, extra_merge_pairs


def build_merge_groups(shows_raw, resolution_map):
    shows_raw = shows_raw.copy()
    shows_raw["norm"] = shows_raw["name"].map(normalize_name)
    groups = []
    for norm, grp in shows_raw.dropna(subset=["norm"]).groupby("norm"):
        ids = grp["tvdb_show_id"].tolist()
        if len(ids) < 2:
            continue
        resolved = resolution_map[
            resolution_map["tvdb_show_id"].isin(ids) & (resolution_map["status"] == "resolved")
        ]
        distinct_tmdb = resolved["tmdb_id"].dropna().unique().tolist()
        if len(distinct_tmdb) == 1:
            state = "canonical_ready"
            canonical_tmdb = int(distinct_tmdb[0])
        elif len(distinct_tmdb) == 0:
            state = "blocked_all_unresolved"
            canonical_tmdb = None
        else:
            state = "conflict_multiple_tmdb_ids"
            canonical_tmdb = None
        groups.append({
            "norm_name": norm,
            "display_name": grp.iloc[0]["name"],
            "member_tvdb_ids": ids,
            "state": state,
            "canonical_tmdb_id": canonical_tmdb,
            "candidate_tmdb_ids": distinct_tmdb,
        })
    return groups


def write_merge_groups_report(groups):
    lines = ["# Stage 3 merge-group proposals\n",
             "Shows whose export name is identical once punctuation/whitespace is stripped. "
             "Per your decision, these are proposed as one canonical show with watch events "
             "unioned -- this file documents each proposal, nothing is applied outside this "
             "script's in-memory reconciliation for shows in `canonical_ready` state.\n"]
    for g in groups:
        lines.append(f"\n## {g['display_name']}  ({g['state']})\n")
        lines.append(f"- member tvdb ids: {g['member_tvdb_ids']}")
        lines.append(f"- candidate tmdb ids seen: {g['candidate_tmdb_ids']}")
        if g["state"] == "canonical_ready":
            lines.append(f"- **canonical tmdb id: {g['canonical_tmdb_id']}** -- watch events "
                         f"from all member ids will be unioned under this show.")
        elif g["state"] == "blocked_all_unresolved":
            lines.append("- BLOCKED: none of the member ids has a resolved tmdb id yet. "
                         "Resolve at least one in resolution_map.csv (see resolution_failures.md) "
                         "and re-run Stage 3.")
        else:
            lines.append("- CONFLICT: member ids resolved to *different* tmdb ids. This means "
                         "they may not actually be the same show, or one resolution is wrong. "
                         "Manually inspect and fix resolution_map.csv, then re-run Stage 3.")
    (INTER / "merge_groups.md").write_text("\n".join(lines), encoding="utf-8")


def diagnose_season_mismatch(export_eps_by_season, tmdb_seasons):
    """For a season present in the export but not lining up with TMDB, produce a
    plain-language diagnostic (not a guess) about what kind of mismatch it looks like."""
    notes = []
    tmdb_season_numbers = set(tmdb_seasons.keys())
    export_season_numbers = set(export_eps_by_season.keys())

    missing_seasons = export_season_numbers - tmdb_season_numbers - {0}
    if missing_seasons:
        notes.append(f"export has season(s) {sorted(missing_seasons)} that don't exist at all "
                      f"in TMDB's season list ({sorted(tmdb_season_numbers)}) -- possible "
                      f"split-cours where TVDB numbered seasons TMDB doesn't, or a season TMDB "
                      f"merged into another.")

    for s in sorted(export_season_numbers & tmdb_season_numbers):
        exp_eps = export_eps_by_season[s]
        tmdb_count = tmdb_seasons[s]
        max_exp_ep = max(exp_eps) if exp_eps else 0
        if max_exp_ep > tmdb_count:
            cumulative_prior = sum(
                c for sn, c in tmdb_seasons.items() if 0 < sn < s
            )
            if abs(max_exp_ep - (cumulative_prior + tmdb_count)) <= 3:
                notes.append(f"season {s}: export episode numbers go up to {max_exp_ep} but TMDB "
                              f"season {s} only has {tmdb_count} episodes -- max is close to the "
                              f"cumulative episode count through this season ({cumulative_prior + tmdb_count}), "
                              f"suggesting the export used **absolute numbering** where TMDB uses "
                              f"**per-season numbering**.")
            else:
                notes.append(f"season {s}: export episode numbers go up to {max_exp_ep}, TMDB "
                              f"season {s} has only {tmdb_count} episodes -- no obvious absolute-"
                              f"numbering explanation, needs a closer look.")
    return notes


def fetch_full_tmdb_episode_order(session, api_key, tmdb_id, tmdb_seasons):
    """Full (season, episode) list for a show, main content only (season 0 /
    specials excluded), in broadcast order -- used as the alignment target."""
    flat = []
    for sn in sorted(s for s in tmdb_seasons if s != 0):
        sdata = get_json(session, api_key, f"{TMDB_BASE}/tv/{tmdb_id}/season/{sn}",
                          CACHE_SEASON / f"{tmdb_id}_{sn}.json")
        if sdata.get("error"):
            continue
        for e in sorted(sdata.get("episodes", []), key=lambda e: e["episode_number"]):
            flat.append((sn, e["episode_number"]))
    return flat


def compute_position_alignment(session, api_key, flagged_shows, review_rows):
    """For each show with numbering mismatches, propose a mapping by pairing the
    show's distinct watched (season, episode) pairs -- sorted in the export's own
    order -- against TMDB's full episode list in broadcast order, position by
    position. Never auto-approved: written as proposed_season/proposed_episode
    for a human to accept or override. Confidence is measured by checking how
    often this same alignment would have reproduced the *already confirmed*
    clean identity-matches for episodes this show had outside the review set --
    a low agreement rate means the show's watch history isn't simply "watched
    start to finish in order" and the proposal should be trusted less.

    Returns (updated_review_rows, per_show_summary_rows).
    """
    log(f"computing position-alignment proposals for {len(flagged_shows)} shows...")
    proposals = {}  # tmdb_id -> {(export_season, export_episode): (proposed_season, proposed_episode)}
    summary_rows = []

    for tmdb_id, info in flagged_shows.items():
        show_events = info["show_events"]
        details = get_json(session, api_key, f"{TMDB_BASE}/tv/{tmdb_id}", CACHE_TV / f"{tmdb_id}.json")
        tmdb_seasons_for_show = {s["season_number"]: s["episode_count"] for s in details.get("seasons", [])}

        tmdb_flat = fetch_full_tmdb_episode_order(session, api_key, tmdb_id, tmdb_seasons_for_show)

        # Exclude season 0 (specials) and the known episode_number==0-in-a-real-season
        # bulk-mark artifact (Stage 1/3 -- confirmed fake, never a real episode in this
        # export) from the ordering baseline; including either corrupts every position
        # after it with an artificial off-by-one shift.
        export_all = sorted(set(
            (int(r["season_number"]), int(r["episode_number"]))
            for _, r in show_events.iterrows()
            if r["season_number"] != 0 and r["episode_number"] != 0
        ))

        pairing = dict(zip(export_all, tmdb_flat))
        proposals[tmdb_id] = pairing

        # confidence: for watched pairs whose identity mapping already matched TMDB
        # exactly (i.e. the pair IS a valid tmdb (season,episode) itself), does the
        # position-based proposal agree with that already-confirmed identity?
        tmdb_flat_set = set(tmdb_flat)
        confirmed = [p for p in export_all if p in tmdb_flat_set]
        agree = sum(1 for p in confirmed if pairing.get(p) == p)
        agreement_rate = agree / len(confirmed) if confirmed else None

        summary_rows.append({
            "tmdb_id": tmdb_id,
            "show_name": info["display_name"],
            "watched_distinct_episodes": len(export_all),
            "tmdb_total_episodes": len(tmdb_flat),
            "confirmed_anchor_points": len(confirmed),
            "alignment_agreement_on_anchors": f"{agreement_rate:.1%}" if agreement_rate is not None else "n/a",
            "sample_proposal": "; ".join(
                f"S{a[0]}E{a[1]}->S{b[0]}E{b[1]}" for a, b in list(pairing.items())[:3]
            ),
        })

    for row in review_rows:
        pairing = proposals.get(row["tmdb_id"], {})
        proposed = pairing.get((row["export_season"], row["export_episode"]))
        row["proposed_season"] = proposed[0] if proposed else ""
        row["proposed_episode"] = proposed[1] if proposed else ""

    return review_rows, summary_rows


def main():
    load_env()
    api_key = os.environ.get("TMDB_API_KEY")
    if not api_key:
        log("ERROR: TMDB_API_KEY not set")
        sys.exit(1)

    shows_raw = pd.read_csv(INTER / "shows_raw.csv")
    resolution_map = pd.read_csv(INTER / "resolution_map.csv")
    events = pd.read_csv(INTER / "watch_events_episodes.csv")
    events["is_special"] = events["is_special"].astype(bool)

    manual_overrides = load_manual_overrides()
    manual_episode_overrides = load_manual_episode_overrides()
    resolution_map, manually_dropped, extra_merge_pairs = apply_manual_overrides(
        resolution_map, manual_overrides
    )
    log(f"manual_overrides.csv: {len(manual_overrides)} decisions applied "
        f"({(manual_overrides['decision'] == 'resolve').sum()} resolved, "
        f"{(manual_overrides['decision'] == 'drop').sum()} dropped, "
        f"{(manual_overrides['decision'] == 'merge_into').sum()} merged)")

    if len(manual_episode_overrides):
        override_lookup = {
            (r["tvdb_show_id"], r["export_season"], r["export_episode"]):
                (r["override_season"], r["override_episode"])
            for _, r in manual_episode_overrides.iterrows()
        }
        def apply_ep_override(row):
            key = (row["tvdb_show_id"], row["season_number"], row["episode_number"])
            if key in override_lookup:
                row["season_number"], row["episode_number"] = override_lookup[key]
            return row
        events = events.apply(apply_ep_override, axis=1)
        log(f"manual_episode_overrides.csv: {len(manual_episode_overrides)} per-episode "
            f"overrides applied")

    groups = build_merge_groups(shows_raw, resolution_map)

    # fold in manually-specified merge pairs (e.g. Tokyo Ghoul:re -> Tokyo Ghoul), which
    # the automatic same-normalized-name grouping can't find since the names genuinely differ
    for member_id, canonical_id in extra_merge_pairs:
        target_group = None
        for g in groups:
            if canonical_id in g["member_tvdb_ids"]:
                target_group = g
                break
        if target_group is not None:
            target_group["member_tvdb_ids"].append(member_id)
        else:
            canonical_row = resolution_map[
                (resolution_map["tvdb_show_id"] == canonical_id) & (resolution_map["status"] == "resolved")
            ]
            state = "canonical_ready" if len(canonical_row) else "blocked_all_unresolved"
            groups.append({
                "norm_name": f"manual:{canonical_id}",
                "display_name": shows_raw.loc[shows_raw["tvdb_show_id"] == canonical_id, "name"].iloc[0]
                    if (shows_raw["tvdb_show_id"] == canonical_id).any() else str(canonical_id),
                "member_tvdb_ids": [canonical_id, member_id],
                "state": state,
                "canonical_tmdb_id": int(canonical_row.iloc[0]["tmdb_id"]) if len(canonical_row) else None,
                "candidate_tmdb_ids": canonical_row["tmdb_id"].tolist() if len(canonical_row) else [],
            })

    write_merge_groups_report(groups)
    log(f"merge-group candidates: {len(groups)} "
        f"({sum(1 for g in groups if g['state'] == 'canonical_ready')} ready, "
        f"{sum(1 for g in groups if g['state'] == 'blocked_all_unresolved')} blocked, "
        f"{sum(1 for g in groups if g['state'] == 'conflict_multiple_tmdb_ids')} conflicting)")

    grouped_tvdb_ids = set()
    for g in groups:
        grouped_tvdb_ids.update(g["member_tvdb_ids"])

    canonical_shows = []  # {tmdb_id, member_tvdb_ids, display_name}
    for g in groups:
        if g["state"] == "canonical_ready":
            canonical_shows.append({
                "tmdb_id": g["canonical_tmdb_id"],
                "member_tvdb_ids": g["member_tvdb_ids"],
                "display_name": g["display_name"],
            })

    standalone = resolution_map[
        (resolution_map["status"] == "resolved") &
        (~resolution_map["tvdb_show_id"].isin(grouped_tvdb_ids)) &
        (~resolution_map["tvdb_show_id"].isin(manually_dropped))
    ]
    for _, row in standalone.iterrows():
        canonical_shows.append({
            "tmdb_id": int(row["tmdb_id"]),
            "member_tvdb_ids": [row["tvdb_show_id"]],
            "display_name": row["export_name"],
        })

    log(f"{len(canonical_shows)} canonical shows with a usable tmdb id to reconcile "
        f"({len(manually_dropped)} manually dropped, "
        f"{len(resolution_map) - len(standalone) - len(manually_dropped) - sum(len(g['member_tvdb_ids']) for g in groups if g['state']=='canonical_ready')} "
        f"still blocked/unresolved)")

    session = requests.Session()
    clean_rows = []
    review_rows = []
    metadata_rows = []
    summary_lines = []
    flagged_shows = {}

    for i, show in enumerate(canonical_shows, 1):
        tmdb_id = show["tmdb_id"]
        details = get_json(session, api_key, f"{TMDB_BASE}/tv/{tmdb_id}",
                            CACHE_TV / f"{tmdb_id}.json")
        if details.get("error"):
            summary_lines.append(f"- **{show['display_name']}** (tmdb {tmdb_id}): "
                                  f"details fetch failed ({details.get('status_code')}), skipped")
            continue

        genre_ids = {g["id"] for g in details.get("genres", [])}
        origin = details.get("origin_country", [])
        is_anime = (16 in genre_ids) and ("JP" in origin or details.get("original_language") == "ja")
        genre_names = ", ".join(g["name"] for g in details.get("genres", []))

        metadata_rows.append({
            "tmdb_id": tmdb_id,
            "tvdb_ids": ";".join(str(x) for x in show["member_tvdb_ids"]),
            "title": details.get("name"),
            "status": details.get("status"),
            "genres": genre_names,
            "first_aired": details.get("first_air_date"),
            "poster_path": details.get("poster_path"),
            "runtime": (details.get("episode_run_time") or [None])[0],
            "is_anime": is_anime,
        })

        tmdb_seasons = {}
        for s in details.get("seasons", []):
            sn = s["season_number"]
            tmdb_seasons[sn] = s["episode_count"]

        show_events = events[events["tvdb_show_id"].isin(show["member_tvdb_ids"])]
        if show_events.empty:
            continue

        export_eps_by_season = {}
        for sn, grp in show_events.groupby("season_number"):
            export_eps_by_season[int(sn)] = sorted(set(grp["episode_number"].tolist()))

        # fetch per-season episode number sets for seasons the export touches AND tmdb has
        season_episode_sets = {}
        for sn in export_eps_by_season:
            if sn in tmdb_seasons:
                sdata = get_json(
                    session, api_key, f"{TMDB_BASE}/tv/{tmdb_id}/season/{sn}",
                    CACHE_SEASON / f"{tmdb_id}_{sn}.json",
                )
                if not sdata.get("error"):
                    season_episode_sets[sn] = {
                        e["episode_number"] for e in sdata.get("episodes", [])
                    }

        show_has_mismatch = False
        mismatch_rows_for_show = []
        for _, ev in show_events.iterrows():
            sn, en = int(ev["season_number"]), int(ev["episode_number"])
            valid_eps = season_episode_sets.get(sn, set())
            if en in valid_eps:
                clean_rows.append({
                    "tvdb_show_id": ev["tvdb_show_id"], "tvdb_episode_id": ev["tvdb_episode_id"],
                    "tmdb_id": tmdb_id, "season_number": sn, "episode_number": en,
                    "watched_at": ev["watched_at"], "rewatch_index": ev["rewatch_index"],
                    "source": ev["source"],
                })
            elif ev["is_special"]:
                # expected-fail per spec 4.3.5 -- specials frequently absent from TMDB numbering
                mismatch_rows_for_show.append({**ev.to_dict(), "reason": "is_special, not in TMDB season"})
            elif en == 0 and sn != 0:
                # Stage 1 identified 23 rows across the export where a 2016-era bulk-mark
                # wrote episode_number=0 for several genuinely distinct episodes sharing one
                # timestamp -- a source data-quality gap, not a TVDB/TMDB numbering-scheme
                # mismatch. Flag distinctly so it isn't confused with e.g. One Piece's real
                # season-boundary disagreement below. Still needs human review, so still
                # counts toward show_has_mismatch.
                show_has_mismatch = True
                mismatch_rows_for_show.append({
                    **ev.to_dict(),
                    "reason": "episode_number=0 in a non-zero season -- likely the known "
                              "bulk-mark artifact (Stage 1), not a real episode 0; the "
                              "underlying tvdb_episode_id does not resolve on TMDB either "
                              "(checked directly). Probably needs to be identified by watched_at "
                              "context or dropped.",
                })
            else:
                show_has_mismatch = True
                mismatch_rows_for_show.append({**ev.to_dict(), "reason": "no matching TMDB episode"})

        if show_has_mismatch:
            diag = diagnose_season_mismatch(export_eps_by_season, tmdb_seasons)
            for m in mismatch_rows_for_show:
                review_rows.append({
                    "tvdb_show_id": m["tvdb_show_id"], "tvdb_episode_id": m["tvdb_episode_id"],
                    "show_name": show["display_name"], "tmdb_id": tmdb_id,
                    "export_season": m["season_number"], "export_episode": m["episode_number"],
                    "watched_at": m["watched_at"], "reason": m["reason"],
                    "diagnostic": " | ".join(diag) if diag else "",
                    "approved_season": "", "approved_episode": "", "skip": "",
                })
            flagged_shows[tmdb_id] = {
                "display_name": show["display_name"],
                "show_events": show_events,
            }

        if i % 25 == 0 or i == len(canonical_shows):
            log(f"  {i}/{len(canonical_shows)} shows reconciled")

    review_rows, alignment_summary = compute_position_alignment(session, api_key, flagged_shows, review_rows)
    summary_df = pd.DataFrame(alignment_summary).sort_values("watched_distinct_episodes", ascending=False)

    def recommend(row):
        rate = row["alignment_agreement_on_anchors"]
        if rate == "n/a":
            return "review_needed"
        pct = float(rate.rstrip("%"))
        length_gap = abs(row["watched_distinct_episodes"] - row["tmdb_total_episodes"])
        if pct >= 95 and length_gap <= 3:
            return "accept"
        return "review_needed"

    summary_df["recommended_decision"] = summary_df.apply(recommend, axis=1)
    summary_df["decision"] = summary_df["recommended_decision"]

    # Preserve human 'decision' edits from a prior run (this file is fully
    # regenerated every Stage 3 run since the underlying diagnostics can
    # change, but the human's accept/reject call on each show must survive
    # that -- match by tmdb_id and carry the old decision forward).
    prior_path = INTER / "alignment_proposal_summary.csv"
    if prior_path.exists():
        prior = pd.read_csv(prior_path)[["tmdb_id", "decision"]].rename(
            columns={"decision": "prior_decision"}
        )
        summary_df = summary_df.merge(prior, on="tmdb_id", how="left")
        carried = summary_df["prior_decision"].notna()
        summary_df.loc[carried, "decision"] = summary_df.loc[carried, "prior_decision"]
        summary_df = summary_df.drop(columns=["prior_decision"])
        log(f"alignment_proposal_summary.csv: carried forward {carried.sum()} prior human "
            f"decisions from the previous run")

    summary_df.to_csv(INTER / "alignment_proposal_summary.csv", index=False)
    log(f"alignment_proposal_summary.csv: {(summary_df['decision'] == 'accept').sum()}/{len(summary_df)} "
        f"shows recommended for bulk-accept; edit the 'decision' column then run "
        f"apply_alignment_approvals.py")

    pd.DataFrame(clean_rows).to_csv(INTER / "episode_mapping_clean.csv", index=False)
    pd.DataFrame(review_rows).to_csv(INTER / "episode_mapping_review.csv", index=False)
    pd.DataFrame(metadata_rows).to_csv(INTER / "show_metadata.csv", index=False)

    n_shows_clean = len(set(zip(
        pd.DataFrame(clean_rows).get("tvdb_show_id", []),
    ))) if clean_rows else 0
    shows_with_review = pd.DataFrame(review_rows)["tvdb_show_id"].nunique() if review_rows else 0

    summary = [
        "# Stage 3 reconciliation summary\n",
        f"- canonical shows reconciled: {len(canonical_shows)}",
        f"- clean episode-watch rows (identity mapping, ready for Stage 4): {len(clean_rows)}",
        f"- episode-watch rows needing manual review: {len(review_rows)}",
        f"- distinct shows with at least one row needing review: {shows_with_review}",
        "",
        "See `episode_mapping_review.csv` -- fill in `approved_season`/`approved_episode` "
        "(or set `skip`=1 to drop that watch event) and re-run Stage 4 with "
        "`--review-file episode_mapping_review.csv`.",
        "",
        "See `merge_groups.md` for show-identity merge proposals.",
    ] + summary_lines
    (INTER / "stage3_summary.md").write_text("\n".join(summary), encoding="utf-8")

    log("done. " + "; ".join(summary[1:5]))


if __name__ == "__main__":
    main()
