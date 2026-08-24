import httpx

from app.config import TMDB_API_KEY, TMDB_BASE


async def _get(path: str, params: dict | None = None) -> dict:
    p = {"api_key": TMDB_API_KEY}
    if params:
        p.update(params)
    async with httpx.AsyncClient(timeout=15) as client:
        resp = await client.get(f"{TMDB_BASE}{path}", params=p)
        resp.raise_for_status()
        return resp.json()


async def search_multi(query: str) -> list[dict]:
    data = await _get("/search/multi", {"query": query})
    results = []
    for r in data.get("results", []):
        if r.get("media_type") not in ("tv", "movie"):
            continue
        results.append({
            "tmdb_id": r["id"],
            "media_type": r["media_type"],
            "title": r.get("name") or r.get("title"),
            "date": r.get("first_air_date") or r.get("release_date"),
            "poster_path": r.get("poster_path"),
            "overview": r.get("overview"),
        })
    return results


async def get_tv_details(tmdb_id: int) -> dict:
    return await _get(f"/tv/{tmdb_id}")


async def get_tv_season(tmdb_id: int, season_number: int) -> dict:
    return await _get(f"/tv/{tmdb_id}/season/{season_number}")


async def get_movie_details(tmdb_id: int) -> dict:
    return await _get(f"/movie/{tmdb_id}")


async def get_recommendations(tmdb_id: int, media_type: str) -> list[dict]:
    data = await _get(f"/{media_type}/{tmdb_id}/recommendations")
    return data.get("results", [])


async def get_similar(tmdb_id: int, media_type: str) -> list[dict]:
    data = await _get(f"/{media_type}/{tmdb_id}/similar")
    return data.get("results", [])
