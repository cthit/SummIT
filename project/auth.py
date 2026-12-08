from flask import (
    Blueprint,
    render_template,
    redirect,
    url_for,
    session,
    current_app,
    g,
    request,
)
from authlib.integrations.flask_client import OAuth
from functools import wraps
from dotenv import load_dotenv
import logging
import os
import requests

from .permissions import has_capability as _has_capability

logger = logging.getLogger(__name__)

load_dotenv()


def devmode_active():
    return os.getenv("DEV_ENV", "False").lower() in ("true", "1", "t")


# Allow HTTP for local development (required for OAuth2Session)
if devmode_active():
    os.environ["OAUTHLIB_INSECURE_TRANSPORT"] = "1"

gamma_root = os.getenv("GAMMA_ROOT", "https://auth.chalmers.it")
auth_header = os.getenv("AUTH_HEADER", "")
client_api_root = f"{gamma_root}/api/client/v1"
client_api_groups = f"{client_api_root}/groups"
client_api_groups_for = f"{client_api_groups}/for"


auth = Blueprint("auth", __name__)


def get_gamma():
    oauth: OAuth = current_app.extensions["authlib.integrations.flask_client"]
    return oauth.gamma


def is_authenticated():
    return session.get("authenticated", False)


def set_user_in_g():
    g.user = session.get("user")


def login_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if not is_authenticated():
            return redirect(url_for("auth.login"))
        set_user_in_g()
        return f(*args, **kwargs)

    return decorated_function


def has_capability(capability):
    return _has_capability(
        session.get("user"), is_authenticated(), capability
    )


def can_access_admin_pages():
    return has_capability("admin:pages")


@auth.app_context_processor
def inject_admin_page_access():
    return {"can_access_admin_pages": can_access_admin_pages()}


def can_view_early_documents():
    return has_capability("documents:early_access")


def can_upload_after_deadline():
    return has_capability("uploads:deadline_override")


def can_upload_meeting_minutes():
    return has_capability("upload:meeting:minutes")


def login_as_admin_required(f):
    @wraps(f)
    @login_required
    def decorated_function(*args, **kwargs):
        if not can_access_admin_pages():
            return render_template("denied.html"), 401
        return f(*args, **kwargs)

    return decorated_function


@auth.route("/login")
def login():
    if session.get("authenticated"):
        return redirect(url_for("main.index"))
    return render_template("login.html")


@auth.route("/authorize")
def authorize():
    gamma = get_gamma()
    if devmode_active():
        session["selected_extra_groups"] = request.args.getlist("extra_groups")
    public_url = current_app.config.get("PUBLIC_URL", "")
    callback_url = (
        f"{public_url}{url_for('auth.callback')}"
        if public_url
        else url_for("auth.callback", _external=True)
    )
    return gamma.authorize_redirect(callback_url)


@auth.route("/api/auth/callbacks/gamma")
def callback():
    gamma = get_gamma()

    token = gamma.authorize_access_token()

    try:
        user_info_response = gamma.get("/oauth2/userinfo", token=token)
        user_info = user_info_response.json()
    except Exception as e:
        user_info = {
            "message": f"UserInfo unavailable: {e}",
            "scopes": token.get("scope", "N/A"),
        }

    if "scope" not in user_info and token.get("scope"):
        user_info["scopes"] = token.get("scope")

    groups_response = []
    alumni_groups = []
    try:
        id = user_info.get("sub")
        r = requests.Session()
        r.headers.update({"Authorization": auth_header})
        groups_response = r.get(f"{client_api_groups_for}/{id}").json()

        # Keep non-alumni memberships for meeting-document ownership.
        # Key groups on the SUPER-group id (digIT), not the yearly group
        # instance (digit25), and dedupe repeated memberships.
        active_groups_by_id = {}
        for group in groups_response:
            super_group = group.get("superGroup", {})
            if super_group.get("type") == "alumni":
                alumni_groups.append(
                    {
                        "name": group.get("name"),
                        "superGroup": {"id": super_group.get("id")},
                    }
                )
                continue
            super_id = super_group.get("id")
            if not super_id or super_id in active_groups_by_id:
                continue
            active_groups_by_id[super_id] = {
                "id": super_id,
                "prettyName": super_group.get("prettyName", ""),
                "name": super_group.get("name"),
                "post": group.get("post", {}).get("enName"),
            }
        active_groups = list(active_groups_by_id.values())
    # {
    #     "id": "ab44f720-8ed9-48b4-ba2a-6fb2a03db8f6",
    #     "name": "digit25",
    #     "prettyName": "digIT 25",
    #     "superGroup": {
    #         "id": "dea3493e-66e4-44b2-a657-cb57a6840dab",
    #         "name": "digit",
    #         "prettyName": "digIT",
    #         "type": "committee",
    #         "svDescription": "Digitala system",
    #         "enDescription": "Digital systems"
    #     },
    #     "post": {
    #         "id": "2cf9773d-da45-4532-8203-b085baaaf413",
    #         "version": 30,
    #         "svName": "Vice Ordförande",
    #         "enName": "Vice Chairman"
    #     }
    # }

    except Exception:
        logger.exception("Failed to get api information")
        active_groups = []

    # Map group names to their real IDs
    group_id_map = {
        "digit": "dea3493e-66e4-44b2-a657-cb57a6840dab",
        "styrit": "45432d44-0de4-4ed0-88ce-8cdf31b72f73",
        "motespresidit": "cc3fa327-0049-4e1d-b349-57f62223ec55",
    }

    extra_groups = [
        (
            {
                "id": "dev-group-id-devit",
                "name": "devit",
                "prettyName": "DevIT (Chairman)",
                "post": "Chairman",
            }
            if args == "devit_ordf"
            else (
                {
                    "id": "dev-group-id-devit",
                    "name": "devit",
                    "prettyName": "DevIT (Treasurer)",
                    "post": "Treasurer",
                }
                if args == "devit_kass"
                else {
                    "id": group_id_map.get(args, f"dev-group-id-{args}"),
                    "name": args,
                    "prettyName": (
                        "MötespresidIT"
                        if args == "motespresidit"
                        else (
                            "styrIT"
                            if args == "styrit"
                            else (
                                "revisIT"
                                if args == "revisit"
                                else ("digIT" if args == "digit" else args.upper())
                            )
                        )
                    ),
                    "post": "Member",
                }
            )
        )
        for args in session.get("selected_extra_groups", [])
    ]
    session.pop("selected_extra_groups", None)

    essential_user_info = {
        "id": user_info.get("sub"),
        "name": user_info.get("name"),
        "email": user_info.get("email"),
        "cid": user_info.get("cid"),
        "groups": active_groups + extra_groups,
        "alumni": alumni_groups,
        # "active_groups": active_groups,
        # "extra_groups": extra_groups,
    }

    # Store user info in session
    session["user"] = essential_user_info
    # Don't store the full token to save space
    session["authenticated"] = True
    session["admin"] = can_access_admin_pages()

    return redirect(url_for("main.index"))


def clear_auth_session():
    """
    Clear authentication-related session data.

    `user` and `authenticated` keys are removed from the session.
    """
    session.pop("user", None)
    session.pop("authenticated", None)


@auth.route("/logout")
def logout():
    clear_auth_session()
    return redirect(url_for("main.index"))
