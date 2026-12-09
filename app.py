
import os
from datetime import datetime
from functools import wraps

import qrcode
from flask import (
    Flask, render_template, request, redirect,
    url_for, flash, session
)
from flask_sqlalchemy import SQLAlchemy

app = Flask(__name__)

app.config["SECRET_KEY"] = os.environ.get(
    "SECRET_KEY", "change-this-secret-key-before-deployment"
)

database_url = os.environ.get("DATABASE_URL")

if database_url:
    if database_url.startswith("postgres://"):
        database_url = database_url.replace(
            "postgres://", "postgresql://", 1
        )
    app.config["SQLALCHEMY_DATABASE_URI"] = database_url
else:
    app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///glossy_nails.db"

app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
app.config["SQLALCHEMY_ENGINE_OPTIONS"] = {
    "pool_pre_ping": True
}

db = SQLAlchemy(app)

# Change this password before putting your website online.
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "GlossyAdmin123!")


# ---------------- DATABASE TABLES ----------------

class Customer(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    phone = db.Column(db.String(30), unique=True, nullable=False)
    total_visits = db.Column(db.Integer, default=0, nullable=False)


class VisitRequest(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    phone = db.Column(db.String(30), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.now)
    status = db.Column(db.String(20), default="Pending")


class Visit(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    customer_id = db.Column(db.Integer, db.ForeignKey("customer.id"))
    visit_number = db.Column(db.Integer, nullable=False)
    discount_percent = db.Column(db.Integer, default=0)
    visit_date = db.Column(db.DateTime, default=datetime.now)

    customer = db.relationship("Customer", backref="visits")


# ---------------- ADMIN LOGIN ----------------

def admin_required(function):
    @wraps(function)
    def wrapper(*args, **kwargs):
        if not session.get("admin_logged_in"):
            return redirect(url_for("admin_login"))
        return function(*args, **kwargs)
    return wrapper


# ---------------- CUSTOMER WEBSITE ----------------

@app.route("/")
def home():
    # Create a QR code that opens the customer request page.
    qr_folder = os.path.join(app.static_folder, "qr")
    os.makedirs(qr_folder, exist_ok=True)

    qr_url = url_for("customer_request", _external=True)
    qr_path = os.path.join(qr_folder, "visit.png")

    qr = qrcode.make(qr_url)
    qr.save(qr_path)

    return render_template("index.html")


@app.route("/request", methods=["GET", "POST"])
def customer_request():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        phone = request.form.get("phone", "").strip()

        if not name or not phone:
            flash("Please enter your name and phone number.", "error")
            return redirect(url_for("customer_request"))

        # Avoid creating another pending request for the same phone.
        existing = VisitRequest.query.filter_by(
            phone=phone, status="Pending"
        ).first()

        if existing:
            flash("You already have a pending visit request.", "info")
            return redirect(url_for("customer_request"))

        new_request = VisitRequest(name=name, phone=phone)
        db.session.add(new_request)
        db.session.commit()

        flash("Your visit request has been sent to glossyy nailss!", "success")
        return redirect(url_for("customer_request"))

    return render_template("customer_request.html")


# ---------------- ADMIN PAGES ----------------

@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        password = request.form.get("password", "")

        if password == ADMIN_PASSWORD:
            session["admin_logged_in"] = True
            return redirect(url_for("dashboard"))

        flash("Incorrect password. Please try again.", "error")

    return render_template("admin_login.html")


@app.route("/admin/logout")
def admin_logout():
    session.clear()
    return redirect(url_for("admin_login"))


@app.route("/admin")
@admin_required
def dashboard():
    pending_requests = VisitRequest.query.filter_by(
        status="Pending"
    ).order_by(VisitRequest.created_at.desc()).all()

    customers = Customer.query.order_by(Customer.name).all()

    return render_template(
        "dashboard.html",
        pending_requests=pending_requests,
        customers=customers
    )


# ---------------- APPROVE OR REJECT VISITS ----------------

@app.route("/admin/approve/<int:request_id>", methods=["POST"])
@admin_required
def approve_visit(request_id):
    visit_request = db.session.get(VisitRequest, request_id)

    if not visit_request:
        flash("Visit request not found.", "error")
        return redirect(url_for("dashboard"))

    if visit_request.status != "Pending":
        flash("This request has already been processed.", "info")
        return redirect(url_for("dashboard"))

    customer = Customer.query.filter_by(
        phone=visit_request.phone
    ).first()

    if not customer:
        customer = Customer(
            name=visit_request.name,
            phone=visit_request.phone,
            total_visits=0
        )
        db.session.add(customer)
        db.session.flush()
    else:
        customer.name = visit_request.name

    # Add exactly one approved visit.
    customer.total_visits += 1
    visit_number = customer.total_visits

    # 50% discount on visits 7, 14, 21, 28, etc.
    discount = 50 if visit_number % 7 == 0 else 0

    visit = Visit(
        customer_id=customer.id,
        visit_number=visit_number,
        discount_percent=discount
    )

    visit_request.status = "Approved"

    db.session.add(visit)
    db.session.commit()

    if discount:
        flash(
            f"Visit approved! {customer.name} earned 50% OFF on visit {visit_number}!",
            "success"
        )
    else:
        flash(
            f"Visit approved! {customer.name} now has {visit_number} visits.",
            "success"
        )

    return redirect(url_for("dashboard"))


@app.route("/admin/reject/<int:request_id>", methods=["POST"])
@admin_required
def reject_visit(request_id):
    visit_request = db.session.get(VisitRequest, request_id)

    if visit_request and visit_request.status == "Pending":
        visit_request.status = "Rejected"
        db.session.commit()
        flash("Visit request rejected.", "info")

    return redirect(url_for("dashboard"))


# ---------------- CUSTOMER DETAILS ----------------

@app.route("/admin/customer/<int:customer_id>")
@admin_required
def customer_details(customer_id):
    customer = db.get_or_404(Customer, customer_id)

    progress = customer.total_visits % 7
    visits_until_reward = 7 - progress if progress else 7

    return render_template(
        "customer_details.html",
        customer=customer,
        progress=progress,
        visits_until_reward=visits_until_reward
    )


# ---------------- START WEBSITE ----------------

with app.app_context():
    db.create_all()


if __name__ == "__main__":
    app.run(debug=True)
