from flask import Blueprint, jsonify, render_template, request
from flask_login import current_user, login_required

from app.services.environmental_service import get_user_environmental_summary

env_bp = Blueprint("environmental", __name__)


@env_bp.route("/environmental-dashboard")
@login_required
def dashboard():
    year = request.args.get("year", type=int)
    summary = get_user_environmental_summary(current_user.id, year=year)
    return render_template("environmental_dashboard.html", summary=summary)


@env_bp.route("/api/environmental-stats")
@login_required
def stats_api():
    year = request.args.get("year", type=int)
    summary = get_user_environmental_summary(current_user.id, year=year)
    # Exclude ORM objects from JSON response
    api_payload = {k: v for k, v in summary.items() if k != "recent_stats"}
    return jsonify(api_payload)
