import argparse
import json
import os
from datetime import datetime, timezone
from uuid import UUID

from dotenv import load_dotenv
from supabase import create_client


def main():
    parser = argparse.ArgumentParser(description="Publish upcoming NFL projections")
    parser.add_argument("--season", required=True, type=int)
    parser.add_argument("--position", required=True, choices=("WR", "RB", "QB", "TE"))
    parser.add_argument("--scoring", required=True, choices=("ppr", "half", "standard"))
    parser.add_argument("--job-id", type=UUID)
    args = parser.parse_args()

    load_dotenv(".env.local")
    db = create_client(os.environ["SUPABASE_URL"], os.environ["SUPABASE_SECRET_KEY"])
    job_id = str(args.job_id) if args.job_id else None
    if job_id is None:
        job = db.rpc("request_nfl_prediction", {
            "p_season": args.season, "p_position": args.position,
            "p_scoring": args.scoring, "p_manual": True,
        }).execute().data
        if not job["dispatch"]:
            print(f"Job {job['id']} is already {job['status']}.")
            return
        job_id = job["id"]

    claimed = (
        db.table("nfl_prediction_jobs").update({"status": "running"})
        .eq("id", job_id).eq("status", "queued")
        .eq("season", args.season).eq("position", args.position).eq("scoring", args.scoring)
        .execute().data
    )
    if not claimed:
        print(f"Job {job_id} is no longer queued for these inputs.")
        return

    try:
        from AiNFLProject.fantasy_ml import predict_upcoming_week_topn

        frame = predict_upcoming_week_topn(args.season, args.position, args.scoring, top_n=50)
        if frame.empty or frame["predicted_week"].nunique() != 1:
            raise ValueError("The model did not return projections for a single upcoming week.")
        week = int(frame["predicted_week"].iloc[0])
        rows = json.loads(frame.to_json(orient="records"))
        db.rpc("publish_nfl_prediction", {
            "p_job_id": job_id, "p_week": week, "p_rows": rows,
        }).execute()
        print(f"Published {len(rows)} {args.position} projections for {args.season} Week {week} ({args.scoring}).")
    except Exception:
        try:
            db.table("nfl_prediction_jobs").update({
                "status": "failed", "finished_at": datetime.now(timezone.utc).isoformat(),
            }).eq("id", job_id).eq("status", "running").execute()
        except Exception as status_error:
            print(f"Could not update job status: {type(status_error).__name__}")
        raise


if __name__ == "__main__":
    main()
