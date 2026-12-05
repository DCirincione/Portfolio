from datetime import datetime, timedelta, timezone
from typing import Annotated, Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.templating import Jinja2Templates
from fastapi.staticfiles import StaticFiles
import httpx
from supabase import create_client
from dotenv import load_dotenv
import os
import json
import random

load_dotenv(".env.local")

SUPABASE_URL = os.getenv("SUPABASE_URL")
SUPABASE_KEY = os.getenv("SUPABASE_SECRET_KEY")

supabase = create_client(SUPABASE_URL, SUPABASE_KEY)

app = FastAPI()

app.mount("/static", StaticFiles(directory="static"), name="static")
templates = Jinja2Templates(directory="templates")

@app.get("/")
def home(request: Request):
    return templates.TemplateResponse(request, "index.html")

@app.get("/api/projects")
def get_projects():
    response = supabase.table("projects").select("*").order("display_order").execute()
    return response.data

@app.get("/api/work")
def get_work():
    response = supabase.table("work").select("*").order("display_order").execute()
    return response.data

@app.get("/project/{project_id}")
def project_page(request: Request, project_id: int):
    return templates.TemplateResponse(request, "project.html", {"project_id": project_id})
    
@app.get("/api/projects/{project_id}")
def get_project(project_id: int):
    response = supabase.table("projects").select("*").eq("id", project_id).single().execute()
    return response.data

@app.get("/about")
def about_page(request: Request):
    return templates.TemplateResponse(request, "about.html")


###Interactive Prudh Project
all_games = {}
def load_game_log(filepath, game_num):
    import sys
    sys.path.insert(0, 'prudhaProject')
    import GameRules as Grules

    statelist = []
    movelist = []
    players = {}

    def initial_state(filename):
        logfile = open(filename)
        line_num = 0
        for line in logfile:
            if line_num == 4:
                return json.loads(line)
            line_num += 1
        return {}
    
    game_state = initial_state(filepath)
    logfile = open(filepath)
    line_num = 0

    for line in logfile:
        if line_num == 0:
            words = line.split()
            players['Light'] = words[3]
        if line_num == 1:
            words = line.split()
            players['Dark'] = words[3]
        if line_num == 2:
            words = line.split()
            game_state['Turn'] = words[0]
        if line[0] == "{":
            dict = json.loads(line)
            if 'Row' in dict:
                game_state = Grules.playMove(game_state, dict)
                movelist.append(dict)
            else:
                game_state = dict
            statelist.append(game_state)
        line_num += 1

    all_games[game_num] = {
        'statelist': statelist,
        'movelist': movelist,
        'players': players
    }

def load_all_games():
    game_dir = 'prudhaProject/game_data'
    for i, filename in enumerate(sorted(os.listdir(game_dir))):
        if filename.endswith('.log'):
            load_game_log(os.path.join(game_dir, filename), i)

load_all_games()

@app.get("/demo/{project_id}")
def demo_page(request: Request, project_id: int):
    if project_id == 5:
        game_num = random.randint(0, len(all_games) - 1)
        return templates.TemplateResponse(request, "watchgame.html", {"game_num": game_num})
    if project_id == 6:
        return templates.TemplateResponse(request, "stats_predictor.html", {
            "current_season": current_nfl_season(),
        })
    
@app.get("/getplayers/")
def getplayers(game: int = 0):
    return all_games[game]['players']

@app.get("/gamestate/{num}")
def gamestate(num: int, game: int = 0):
    statelist = all_games[game]['statelist']
    if num < 0:
        num = 0
    if num >= len(statelist):
        num = len(statelist) - 1
    return statelist[num]

@app.get("/gamemove/{num}")
def gamemove(num: int, game: int = 0):
    movelist = all_games[game]['movelist']
    if num < 0:
        num = 0
    if num >= len(movelist):
        return {"Row": -1, "Col": -1, "Direction": "W"}
    return movelist[num]


# NFL Stat Predictor
Position = Literal["WR", "RB", "QB", "TE"]
Scoring = Literal["ppr", "half", "standard"]
PlayerLimit = Annotated[int, Query(ge=1, le=50)]


def current_nfl_season():
    today = datetime.now(ZoneInfo("America/New_York"))
    return today.year - int(today.month <= 2)


def prediction_rows(job_id, week, top):
    rows = (
        supabase.table("nfl_predictions").select("*")
        .eq("publication_id", job_id)
        .order("predicted_fantasy_points", desc=True, nullsfirst=False)
        .order("player_name").limit(top).execute().data
    )
    return {"status": "completed", "mode": "prediction", "week": week, "rows": rows}


@app.get("/api/nfl/projections")
def get_nfl_projections(position: Position = "WR", season: int | None = None,
                        scoring: Scoring = "ppr", top: PlayerLimit = 10):
    season = season if season is not None else current_nfl_season()
    predictions = supabase.table("nfl_predictions")
    latest_job = (
        supabase.table("nfl_prediction_jobs").select("id,week")
        .eq("season", season).eq("position", position).eq("scoring", scoring)
        .eq("status", "completed").order("created_at", desc=True).limit(1).execute().data
    )
    if latest_job:
        return prediction_rows(latest_job[0]["id"], latest_job[0]["week"], top)

    latest = (
        predictions.select("week,mode").eq("position", position)
        .eq("season", season).eq("scoring", scoring).is_("publication_id", "null")
        .order("week", desc=True, nullsfirst=False).order("mode", desc=True).limit(1).execute().data
    )
    if not latest:
        return {"status": "empty", "rows": []}

    week, mode = latest[0]["week"], latest[0]["mode"]
    score = "predicted_fantasy_points" if mode == "prediction" else "fantasy_points"
    rows = (
        predictions.select("*").eq("position", position).eq("season", season).eq("scoring", scoring)
        .eq("week", week).eq("mode", mode).is_("publication_id", "null")
        .order(score, desc=True, nullsfirst=False).order("player_name").limit(top).execute().data
    )
    return {"status": "completed", "mode": mode, "week": week, "rows": rows}


@app.post("/api/nfl/projections")
def request_nfl_projections(position: Position = "WR", season: int | None = None,
                            scoring: Scoring = "ppr", top: PlayerLimit = 10):
    current_season = current_nfl_season()
    season = season if season is not None else current_season
    if season != current_season:
        return get_nfl_projections(position, season, scoring, top)

    token = os.getenv("NFL_GITHUB_TOKEN")
    repository = os.getenv("NFL_GITHUB_REPOSITORY")
    if not token or not repository:
        return get_nfl_projections(position, season, scoring, top)

    job = supabase.rpc("request_nfl_prediction", {
        "p_season": season, "p_position": position, "p_scoring": scoring,
    }).execute().data
    if job["status"] == "completed":
        return prediction_rows(job["id"], job["week"], top)
    if not job["dispatch"]:
        return {"status": job["status"], "job_id": job["id"]}

    try:
        response = httpx.post(
            f"https://api.github.com/repos/{repository}/actions/workflows/nfl-predictions.yml/dispatches",
            headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"},
            json={
                "ref": os.getenv("NFL_GITHUB_REF", "main"),
                "inputs": {"season": str(season), "position": position, "scoring": scoring, "job_id": job["id"]},
            },
            timeout=8,
        )
        response.raise_for_status()
    except httpx.HTTPError as error:
        if isinstance(error, httpx.HTTPStatusError):
            print(f"NFL workflow dispatch rejected: HTTP {error.response.status_code}")
        else:
            print(f"NFL workflow dispatch failed: {type(error).__name__}")
        supabase.table("nfl_prediction_jobs").update({
            "status": "failed", "finished_at": datetime.now(timezone.utc).isoformat(),
        }).eq("id", job["id"]).eq("status", "queued").execute()
        raise HTTPException(503, "Could not start the prediction job. Please try again in a few minutes.") from error

    return {"status": "queued", "job_id": job["id"]}


@app.get("/api/nfl/prediction-jobs/{job_id}")
def get_nfl_prediction_job(job_id: UUID, top: PlayerLimit = 10):
    jobs = (
        supabase.table("nfl_prediction_jobs").select("status,week,created_at")
        .eq("id", str(job_id)).limit(1).execute().data
    )
    if not jobs:
        raise HTTPException(404, "Prediction job not found.")

    job = jobs[0]
    if job["status"] == "completed":
        return prediction_rows(str(job_id), job["week"], top)
    if (job["status"] in ("queued", "running")
            and datetime.now(timezone.utc) - datetime.fromisoformat(job["created_at"]) >= timedelta(minutes=20)):
        return {"status": "failed"}
    return {"status": job["status"]}
