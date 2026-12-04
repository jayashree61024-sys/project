from flask import Blueprint, jsonify, redirect, render_template, url_for
from flask_login import current_user, login_required

from app.extensions import db
from app.models import Message, Notification

notifications_bp = Blueprint("notifications", __name__)


@notifications_bp.route("/notifications")
@login_required
def list_notifications():
    items = (
        Notification.query.filter_by(user_id=current_user.id)
        .order_by(Notification.created_at.desc())
        .limit(50)
        .all()
    )
    return render_template("notifications.html", notifications=items)


@notifications_bp.route("/notifications/<int:notification_id>/read", methods=["POST"])
@login_required
def mark_read(notification_id: int):
    notif = db.session.get(Notification, notification_id)
    if notif and notif.user_id == current_user.id:
        notif.is_read = True
        db.session.commit()
        if notif.action_url:
            return redirect(notif.action_url)
    return redirect(url_for("notifications.list_notifications"))


@notifications_bp.route("/notifications/read-all", methods=["POST"])
@login_required
def mark_all_read():
    Notification.query.filter_by(user_id=current_user.id, is_read=False).update(
        {"is_read": True}, synchronize_session=False
    )
    db.session.commit()
    return redirect(url_for("notifications.list_notifications"))


@notifications_bp.route("/api/unread-counts")
@login_required
def unread_counts():
    unread_messages = Message.query.filter_by(
        recipient_id=current_user.id, is_read=False
    ).count()
    unread_notifications = Notification.query.filter_by(
        user_id=current_user.id, is_read=False
    ).count()
    return jsonify(
        {
            "unread_messages": unread_messages,
            "unread_notifications": unread_notifications,
        }
    )
