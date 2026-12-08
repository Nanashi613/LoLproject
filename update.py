import os
import json
import time
import urllib.parse
import requests
from datetime import datetime, timezone

API_KEY = os.environ["RIOT_API_KEY"]
HEADERS = {"X-Riot-Token": API_KEY}

# Configura tus cuentas aquí:
ACCOUNTS = [
    {"name": "Nanashi", "CERT": "LAS", "platform": "la2", "region": "americas"},
    {"name": "ICE MELT", "LAS": "LAS", "platform": "la2", "region": "americas"},
    {"name": "Rain雨", "71st": "LAS", "platform": "la2", "region": "americas"},
    {"name": "PONGAN PHONK", "AURA": "LAS", "platform": "la2", "region": "americas"},
    
]

LANE_MAP = {
    "TOP": "TOP",
    "JUNGLE": "JUNGLE",
    "MIDDLE": "MID",
    "BOTTOM": "ADC",
    "UTILITY": "SUPP",
}

def get_json(url):
    while True:
        time.sleep(1.25)  # Respeta el límite de 100 peticiones cada 2 minutos de Riot
        res = requests.get(url, headers=HEADERS, timeout=15)
        if res.status_code == 429:
            retry_after = int(res.headers.get("Retry-After", 10))
            time.sleep(retry_after + 1)
            continue
        res.raise_for_status()
        return res.json()

def get_ddragon_version():
    res = requests.get("https://ddragon.leagueoflegends.com/api/versions.json", timeout=10)
    return res.json()[0]

def load_existing_data():
    if os.path.exists("data.json"):
        with open("data.json", "r", encoding="utf-8") as f:
            data = json.load(f)
            if "processed_matches" in data and "accounts_data" in data:
                return data
    return {
        "updated_at": "",
        "ddragon_version": "14.24.1",
        "processed_matches": [],
        "accounts_data": {}
    }

def main():
    data = load_existing_data()
    data["ddragon_version"] = get_ddragon_version()
    data["updated_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    processed_set = set(data["processed_matches"])

    for acc in ACCOUNTS:
        riot_id = f"{acc['name']}#{acc['tag']}"
        g_name = urllib.parse.quote(acc["name"])
        t_line = urllib.parse.quote(acc["tag"])
        region = acc["region"]
        platform = acc["platform"]

        acc_entry = data["accounts_data"].setdefault(riot_id, {
            "riot_id": riot_id,
            "platform": platform.upper(),
            "rank": {"tier": "UNRANKED", "rank": "", "lp": 0, "wins": 0, "losses": 0},
            "recent_matches": [],
            "champions": {}
        })

        # 1. Obtener PUUID
        account_info = get_json(
            f"https://{region}.api.riotgames.com/riot/account/v1/accounts/by-riot-id/{g_name}/{t_line}"
        )
        puuid = account_info["puuid"]

        # 2. Actualizar Elo (Ranked Solo/Duo)
        leagues = get_json(
            f"https://{platform}.api.riotgames.com/lol/league/v4/entries/by-puuid/{puuid}"
        )
        soloq = next((q for q in leagues if q["queueType"] == "RANKED_SOLO_5x5"), None)
        acc_entry["rank"] = {
            "tier": soloq["tier"] if soloq else "UNRANKED",
            "rank": soloq["rank"] if soloq else "",
            "lp": soloq["leaguePoints"] if soloq else 0,
            "wins": soloq["wins"] if soloq else 0,
            "losses": soloq["losses"] if soloq else 0,
        }

        # 3. Revisar últimas 30 partidas (solo descarga las que aún no están en data.json)
        match_ids = get_json(
            f"https://{region}.api.riotgames.com/lol/match/v5/matches/by-puuid/{puuid}/ids?count=30"
        )

        new_matches = []
        for m_id in match_ids:
            unique_key = f"{riot_id}:{m_id}"
            if unique_key in processed_set:
                continue

            match = get_json(f"https://{region}.api.riotgames.com/lol/match/v5/matches/{m_id}")
            info = match["info"]
            participants = info["participants"]

            player = next(p for p in participants if p["puuid"] == puuid)
            raw_pos = player.get("teamPosition", "")
            lane = LANE_MAP.get(raw_pos, "OTRO")
            champ = player["championName"]
            win = player["win"]

            # Buscar rival directo en la misma línea
            opponent_champ = None
            if raw_pos in LANE_MAP:
                opponent = next(
                    (p for p in participants if p["teamId"] != player["teamId"] and p.get("teamPosition") == raw_pos),
                    None
                )
                if opponent:
                    opponent_champ = opponent["championName"]

            # Acumular estadísticas por campeón -> línea -> matchup
            champ_stats = acc_entry["champions"].setdefault(champ, {"lanes": {}})
            lane_stats = champ_stats["lanes"].setdefault(lane, {
                "games": 0,
                "wins": 0,
                "kills": 0,
                "deaths": 0,
                "assists": 0,
                "matchups": {}
            })

            lane_stats["games"] += 1
            lane_stats["wins"] += 1 if win else 0
            lane_stats["kills"] += player["kills"]
            lane_stats["deaths"] += player["deaths"]
            lane_stats["assists"] += player["assists"]

            if opponent_champ:
                mu = lane_stats["matchups"].setdefault(opponent_champ, {"games": 0, "wins": 0})
                mu["games"] += 1
                mu["wins"] += 1 if win else 0

            new_matches.append({
                "match_id": m_id,
                "timestamp": info.get("gameEndTimestamp", info.get("gameCreation", 0)),
                "champion": champ,
                "lane": lane,
                "opponent": opponent_champ,
                "win": win,
                "kda": f"{player['kills']}/{player['deaths']}/{player['assists']}",
                "queue_id": info.get("queueId", 0)
            })

            processed_set.add(unique_key)
            data["processed_matches"].append(unique_key)

        # Combinar partidas nuevas con las recientes y mantener las últimas 25 por cuenta
        combined = new_matches + acc_entry["recent_matches"]
        combined.sort(key=lambda x: x["timestamp"], reverse=True)
        acc_entry["recent_matches"] = combined[:25]

    # Limitar el historial de IDs guardados para que el archivo no crezca infinito
    data["processed_matches"] = data["processed_matches"][-3000:]

    with open("data.json", "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

if __name__ == "__main__":
    main()
