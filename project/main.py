from flask import (
    Blueprint,
    abort,
    flash,
    g,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

from .auth import (
    can_access_admin_pages,
    devmode_active,
    login_as_admin_required,
    login_required,
)
from .mail_example import example_simple_mail
from .i18n import LANGUAGES, t

main = Blueprint("main", __name__)


@main.route("/")
def index():
    return render_template(
        "index.html",
        user=session.get("user") if session.get("authenticated") else None,
        can_access_admin_pages=can_access_admin_pages(),
    )


@main.route("/admin/pages")
@login_as_admin_required
def admin_pages():
    return render_template("admin_pages.html")


@main.route("/lang/<lang_code>")
def set_language(lang_code):
    if lang_code in LANGUAGES:
        session["lang"] = lang_code
    return redirect(request.referrer or url_for("main.index"))


@main.route("/profile")
@login_required
def profile():
    return render_template(
        "profile.html", user=g.get("user"), dev_mode=devmode_active()
    )


@main.route("/profile/test-mail", methods=["POST"])
@login_required
def test_mail():
    if not devmode_active():
        abort(404)

    example_simple_mail()
    flash("Test email sent.")
    return redirect(url_for("main.profile"))
