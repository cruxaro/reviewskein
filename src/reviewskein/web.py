import hmac
import secrets

from flask import Flask, abort, flash, g, redirect, render_template, request, session, url_for
from jinja2 import StrictUndefined

from .contracts import TYPES, WorkbenchError, canonical, decode


def create_app(ledger, key):
    app = Flask(__name__)
    app.jinja_env.undefined = StrictUndefined
    app.config.update(
        SECRET_KEY=key,
        TRUSTED_HOSTS=["127.0.0.1"],
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Strict",
        MAX_CONTENT_LENGTH=400_000,
        MAX_FORM_MEMORY_SIZE=380_000,
    )

    @app.before_request
    def prepare():
        if request.routing_exception:
            raise request.routing_exception
        name = session.get("actor")
        g.actor = ledger.identity(name) if name else None
        if request.method == "POST":
            expected = session.get("csrf")
            if not expected or not hmac.compare_digest(
                request.form.get("csrf", "").encode(), expected.encode()
            ):
                abort(403)
        if not g.actor and request.endpoint not in ("login", "static"):
            return redirect(url_for("login"))
        return None

    @app.context_processor
    def common():
        if "csrf" not in session:
            session["csrf"] = secrets.token_urlsafe(24)
        return {"csrf": session["csrf"]}

    @app.after_request
    def headers(response):
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Content-Security-Policy"] = (
            "default-src 'none'; style-src 'self'; form-action 'self'; "
            "base-uri 'none'; frame-ancestors 'none'; img-src 'self'"
        )
        response.headers["Referrer-Policy"] = "no-referrer"
        return response

    @app.errorhandler(WorkbenchError)
    def bad_action(error):
        return render_template("message.html", message=str(error), title="Action unavailable"), 422

    @app.errorhandler(403)
    def denied(_error):
        return render_template(
            "message.html",
            message="Your session or role cannot perform this action.",
            title="Access denied",
        ), 403

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if request.method == "POST":
            try:
                name, _role = ledger.authenticate(request.form["name"], request.form["token"])
            except WorkbenchError:
                return render_template(
                    "login.html", error="Check your actor name and access token."
                ), 401
            session.clear()
            session["actor"] = name
            return redirect(url_for("dashboard"), 303)
        return render_template("login.html", error=None)

    @app.post("/logout")
    def logout():
        session.clear()
        return redirect(url_for("login"), 303)

    @app.get("/")
    def dashboard():
        runs = ledger.runs()
        totals = {
            status: sum(run["data"]["gate"]["status"] == status for run in runs)
            for status in ("PASS", "FAIL", "UNKNOWN")
        }
        return render_template("runs.html", runs=runs, totals=totals)

    @app.get("/runs/<ref>")
    def run_view(ref):
        run, decisions, state = ledger.run_record(ref)
        app_doc = ledger.document("application", run["data"]["application"])
        model_doc = ledger.document("model", run["data"]["model"])
        suite_doc = ledger.document("suite", run["data"]["suite"])
        policy_doc = ledger.document("policy", run["data"]["policy"])
        cases = {case["id"]: case for case in suite_doc["data"]["cases"]}
        return render_template(
            "run.html",
            run=run,
            decisions=decisions,
            state=state,
            cases=cases,
            documents={
                "application": app_doc,
                "model": model_doc,
                "suite": suite_doc,
                "policy": policy_doc,
            },
        )

    @app.route("/evaluate", methods=["GET", "POST"])
    def new_run():
        if g.actor[1] != "operator":
            abort(403)
        if request.method == "POST":
            ref = ledger.run(
                g.actor,
                request.form["application"],
                request.form["suite"],
                request.form["policy"],
                baseline_id=request.form.get("baseline") or None,
                web=True,
            )
            return redirect(url_for("run_view", ref=ref), 303)
        choices = {kind: ledger.documents(kind) for kind in ("application", "suite", "policy")}
        return render_template("evaluate.html", choices=choices, runs=ledger.runs())

    @app.post("/runs/<ref>/replay")
    def replay(ref):
        if g.actor[1] != "operator":
            abort(403)
        new = ledger.run(g.actor, None, None, None, replay_id=ref, web=True)
        return redirect(url_for("run_view", ref=new), 303)

    @app.post("/runs/<ref>/review")
    def review(ref):
        if g.actor[1] != "reviewer":
            abort(403)
        ledger.review(g.actor, ref, request.form["decision"], request.form["rationale"])
        flash("Decision recorded.")
        return redirect(url_for("run_view", ref=ref), 303)

    @app.get("/compare")
    def comparison():
        before = request.args.get("before", "")
        after = request.args.get("after", "")
        changes = ledger.comparison(before, after) if before and after else None
        return render_template(
            "compare.html", runs=ledger.runs(), before=before, after=after, changes=changes
        )

    @app.get("/inventory")
    def inventory():
        return render_template(
            "inventory.html", groups={kind: ledger.documents(kind) for kind in TYPES}
        )

    @app.get("/inventory/<kind>/<ref>")
    def document(kind, ref):
        import json

        item = ledger.document(kind, ref)
        return render_template(
            "document.html", kind=kind, item=item, body=json.dumps(item["data"], indent=2)
        )

    @app.route("/inventory/register", methods=["GET", "POST"])
    def register():
        if g.actor[1] != "operator":
            abort(403)
        if request.method == "POST":
            kind = request.form["kind"]
            ref = ledger.put(g.actor, kind, decode(request.form["body"]))
            flash("Revision registered.")
            return redirect(url_for("document", kind=kind, ref=ref), 303)
        return render_template("register.html", kinds=TYPES)

    @app.get("/audit")
    def audit():
        if g.actor[1] not in ("auditor", "reviewer"):
            abort(403)
        return app.response_class(
            canonical(ledger.export()) + "\n",
            mimetype="application/json",
            headers={"Content-Disposition": 'attachment; filename="reviewskein-audit.json"'},
        )

    return app
