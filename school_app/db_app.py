import calendar
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta
from functools import wraps
from pathlib import Path

from flask import Flask, abort, flash, g, jsonify, redirect, render_template, request, session, url_for
from sqlalchemy import Date, DateTime, ForeignKey, Integer, String, Text, create_engine, func, inspect, select, text
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, relationship, sessionmaker
from werkzeug.security import check_password_hash, generate_password_hash

try:
    from authlib.integrations.flask_client import OAuth
except ImportError:  # pragma: no cover - optional in local tests
    OAuth = None

try:
    from pypdf import PdfReader
except ImportError:  # pragma: no cover - handled at runtime if dependency is missing
    PdfReader = None


BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_SQLITE_PATH = Path(os.getenv("LOCALAPPDATA", str(BASE_DIR))) / "class_home_app" / "class_home.db"
ROLE_LABELS = {
    "admin": "운영 관리자",
    "teacher": "교사",
    "career": "취업 담당",
    "student": "학생",
}
CLASS_ROLE_LABELS = {
    "teacher": "교사",
    "student": "학생",
    "career": "취업 담당",
}
MEMBERSHIP_STATUS_LABELS = {
    "approved": "???",
    "pending": "?? ??",
    "invited": "???",
}
OFFICE_OPTIONS = [
    {"code": "B10", "name": "????????"},
    {"code": "C10", "name": "????????"},
    {"code": "D10", "name": "????????"},
    {"code": "E10", "name": "????????"},
    {"code": "F10", "name": "????????"},
    {"code": "G10", "name": "????????"},
    {"code": "H10", "name": "????????"},
    {"code": "I10", "name": "??????????"},
    {"code": "J10", "name": "??????"},
    {"code": "K10", "name": "??????????"},
    {"code": "M10", "name": "???????"},
    {"code": "N10", "name": "???????"},
    {"code": "P10", "name": "??????????"},
    {"code": "Q10", "name": "???????"},
    {"code": "R10", "name": "???????"},
    {"code": "S10", "name": "???????"},
    {"code": "T10", "name": "??????????"},
]
SCHEDULE_SOURCE_OPTIONS = [
    ("pdf", "PDF ?? ??"),
    ("neis", "NEIS ???? API"),
]
MONTH_CHAR = chr(0xC6D4)
ACADEMIC_YEAR_TEXT = "".join(chr(code) for code in (0xD559, 0xB144, 0xB3C4))
DEFAULT_ALLOWED_EMAIL_DOMAINS = "e-mirim.hs.kr,emirim.hs.kr"


class Base(DeclarativeBase):
    def __getitem__(self, key):
        return getattr(self, key)


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(50), unique=True, nullable=False)
    password_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    email: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    auth_provider: Mapped[str] = mapped_column(String(50), default="local", nullable=False)
    google_sub: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    user_type: Mapped[str] = mapped_column(String(20), default="student", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


class Classroom(Base):
    __tablename__ = "classrooms"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    slug: Mapped[str] = mapped_column(String(40), unique=True, nullable=False)
    title: Mapped[str] = mapped_column(String(120), nullable=False)
    academic_year: Mapped[int] = mapped_column(Integer, nullable=False)
    grade: Mapped[int] = mapped_column(Integer, nullable=False)
    class_number: Mapped[int] = mapped_column(Integer, nullable=False)
    homeroom_teacher_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    archived_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    homeroom_teacher: Mapped[User] = relationship(foreign_keys=[homeroom_teacher_id])


class ClassroomMembership(Base):
    __tablename__ = "classroom_memberships"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    classroom_id: Mapped[int] = mapped_column(ForeignKey("classrooms.id"), nullable=False)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending")
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    invited_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    classroom: Mapped[Classroom] = relationship(foreign_keys=[classroom_id])
    user: Mapped[User] = relationship(foreign_keys=[user_id])
    inviter: Mapped[User | None] = relationship(foreign_keys=[invited_by])


class Event(Base):
    __tablename__ = "events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    event_date: Mapped[date] = mapped_column(Date, nullable=False)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    classroom_id: Mapped[int | None] = mapped_column(ForeignKey("classrooms.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    creator: Mapped[User] = relationship()
    classroom: Mapped[Classroom | None] = relationship()


class EmploymentPost(Base):
    __tablename__ = "employment_posts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    company: Mapped[str] = mapped_column(String(200), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    url: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    classroom_id: Mapped[int | None] = mapped_column(ForeignKey("classrooms.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    creator: Mapped[User] = relationship()
    classroom: Mapped[Classroom | None] = relationship()


class Portfolio(Base):
    __tablename__ = "portfolios"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    summary: Mapped[str] = mapped_column(Text, default="", nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    link: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    classroom_id: Mapped[int | None] = mapped_column(ForeignKey("classrooms.id"), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    student: Mapped[User] = relationship()
    classroom: Mapped[Classroom | None] = relationship()


class Rule(Base):
    __tablename__ = "rules"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    classroom_id: Mapped[int | None] = mapped_column(ForeignKey("classrooms.id"), nullable=True)


class Penalty(Base):
    __tablename__ = "penalties"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    student_name: Mapped[str] = mapped_column(String(100), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    week_start: Mapped[date] = mapped_column(Date, nullable=False)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    classroom_id: Mapped[int | None] = mapped_column(ForeignKey("classrooms.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    creator: Mapped[User] = relationship()
    classroom: Mapped[Classroom | None] = relationship()


class Announcement(Base):
    __tablename__ = "announcements"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    classroom_id: Mapped[int | None] = mapped_column(ForeignKey("classrooms.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    creator: Mapped[User] = relationship()
    classroom: Mapped[Classroom | None] = relationship()


class Assignment(Base):
    __tablename__ = "assignments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    due_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    classroom_id: Mapped[int | None] = mapped_column(ForeignKey("classrooms.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    creator: Mapped[User] = relationship()
    classroom: Mapped[Classroom | None] = relationship()


class Setting(Base):
    __tablename__ = "settings"

    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[str] = mapped_column(Text, default="", nullable=False)


class MealCache(Base):
    __tablename__ = "meal_cache"

    meal_date: Mapped[date] = mapped_column(Date, primary_key=True)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    fetched_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


def create_app():
    app = Flask(
        __name__,
        template_folder=str(BASE_DIR / "templates"),
        static_folder=str(BASE_DIR / "static"),
    )
    app.secret_key = os.getenv("SECRET_KEY", "class-home-secret")
    app.config["DATABASE_URL"] = get_database_url()
    app.permanent_session_lifetime = timedelta(days=30)

    engine = create_engine(app.config["DATABASE_URL"], future=True)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False, future=True)
    app.config["ENGINE"] = engine
    app.config["SESSION_LOCAL"] = SessionLocal

    oauth = None
    if OAuth is not None:
        oauth = OAuth(app)
        google_client_id = os.getenv("GOOGLE_CLIENT_ID", "").strip()
        google_client_secret = os.getenv("GOOGLE_CLIENT_SECRET", "").strip()
        if google_client_id and google_client_secret:
            oauth.register(
                name="google",
                client_id=google_client_id,
                client_secret=google_client_secret,
                server_metadata_url="https://accounts.google.com/.well-known/openid-configuration",
                client_kwargs={"scope": "openid email profile"},
            )
    app.config["OAUTH"] = oauth

    @app.template_filter("date_kor")
    def date_kor(value):
        if not value:
            return "-"
        if isinstance(value, str):
            value = date.fromisoformat(value)
        return value.strftime("%Y.%m.%d")

    @app.template_filter("datetime_kor")
    def datetime_kor(value):
        if not value:
            return "-"
        if isinstance(value, str):
            value = datetime.fromisoformat(value)
        return value.strftime("%Y.%m.%d %H:%M")

    @app.context_processor
    def inject_globals():
        settings = load_settings(g.db) if hasattr(g, "db") else default_settings()
        return {
            "today": date.today(),
            "role_labels": ROLE_LABELS,
            "class_role_labels": CLASS_ROLE_LABELS,
            "membership_status_labels": MEMBERSHIP_STATUS_LABELS,
            "settings": settings,
            "current_classroom": getattr(g, "classroom", None),
        }

    @app.before_request
    def open_session():
        g.db = SessionLocal()
        user_id = session.get("user_id")
        g.user = g.db.get(User, user_id) if user_id else None
        g.classroom = None
        g.membership = None
        classroom_id = session.get("classroom_id")
        if g.user and classroom_id:
            classroom = g.db.get(Classroom, classroom_id)
            membership = get_classroom_membership(g.db, g.user.id, classroom_id) if classroom else None
            if classroom and can_access_classroom(g.user, classroom, membership):
                g.membership = membership
                g.classroom = classroom
            else:
                session.pop("classroom_id", None)
        if g.user and g.classroom is None:
            if g.user.role == "student":
                classroom, membership = select_default_classroom(g.db, g.user)
                if classroom:
                    session["classroom_id"] = classroom.id
                    g.membership = membership
                    g.classroom = classroom

    @app.teardown_request
    def close_session(_error=None):
        db = g.pop("db", None)
        if db is not None:
            db.close()

    with app.app_context():
        ensure_database(engine, SessionLocal)

    @app.route("/")
    def index():
        if not g.user:
            return redirect(url_for("login"))
        return redirect(url_for("dashboard" if g.classroom else "classes"))

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if g.user:
            return redirect(url_for("dashboard" if g.classroom else "classes"))
        if request.method == "POST":
            username = request.form["username"].strip()
            password = request.form["password"].strip()
            remember_me = request.form.get("remember_me") == "1"
            user = g.db.scalar(select(User).where(User.username == username))
            if not user or not user.password_hash or not check_password_hash(user.password_hash, password):
                flash("아이디 또는 비밀번호가 맞지 않습니다.", "error")
            else:
                session.clear()
                session["user_id"] = user.id
                session.permanent = remember_me
                flash(f"{user.name}님, 반갑습니다.", "success")
                return redirect(request.args.get("next") or url_for("classes"))
        return render_template("login.html")

    @app.route("/signup", methods=["GET", "POST"])
    def signup():
        if g.user:
            return redirect(url_for("classes"))

        if request.method == "POST":
            name = request.form["name"].strip()
            email = request.form["email"].strip().lower()
            user_type = request.form["user_type"].strip()

            if not name or not email:
                flash("이름과 학교 이메일을 입력해 주세요.", "error")
            elif user_type not in {"teacher", "student"}:
                flash("가입 유형을 다시 선택해 주세요.", "error")
            elif not is_allowed_school_email(email):
                flash("e-mirim 학교 계정으로만 가입할 수 있습니다.", "error")
            elif g.db.scalar(select(User).where(User.email == email)):
                flash("이미 가입된 이메일입니다. 구글 로그인으로 들어와 주세요.", "error")
            else:
                session["pending_signup"] = {"name": name, "email": email, "user_type": user_type}
                return redirect(url_for("google_login"))

        return render_template("signup.html", allowed_domains=get_allowed_email_domains())

    @app.route("/auth/google")
    def google_login():
        oauth_client = app.config.get("OAUTH")
        if oauth_client is None or not hasattr(oauth_client, "google"):
            flash("Google 로그인을 쓰려면 GOOGLE_CLIENT_ID와 GOOGLE_CLIENT_SECRET 설정이 필요합니다.", "error")
            return redirect(url_for("login"))

        redirect_uri = url_for("google_callback", _external=True)
        allowed_domains = get_allowed_email_domains()
        authorization_params = {}
        if allowed_domains:
            authorization_params["hd"] = allowed_domains[0]
        return oauth_client.google.authorize_redirect(redirect_uri, **authorization_params)

    @app.route("/auth/google/callback")
    def google_callback():
        oauth_client = app.config.get("OAUTH")
        if oauth_client is None or not hasattr(oauth_client, "google"):
            flash("Google 로그인 설정이 아직 완료되지 않았습니다.", "error")
            return redirect(url_for("login"))

        try:
            token = oauth_client.google.authorize_access_token()
        except Exception:
            flash("Google 인증을 완료하지 못했습니다. 다시 시도해 주세요.", "error")
            return redirect(url_for("login"))

        userinfo = token.get("userinfo")
        if not userinfo:
            try:
                userinfo = oauth_client.google.userinfo()
            except Exception:
                userinfo = {}

        email = str(userinfo.get("email", "")).strip().lower()
        google_sub = str(userinfo.get("sub", "")).strip()
        email_verified = bool(userinfo.get("email_verified"))
        pending_signup = session.pop("pending_signup", None)

        if not email or not google_sub or not email_verified:
            flash("학교 이메일이 확인된 Google 계정으로 다시 로그인해 주세요.", "error")
            return redirect(url_for("login"))
        if not is_allowed_school_email(email):
            flash("e-mirim 학교 계정만 사용할 수 있습니다.", "error")
            return redirect(url_for("login"))

        user = g.db.scalar(select(User).where(User.google_sub == google_sub))
        if user is None:
            user = g.db.scalar(select(User).where(User.email == email))

        if user is None:
            if pending_signup is None:
                flash("먼저 회원가입에서 유형을 선택한 뒤 Google 인증을 진행해 주세요.", "error")
                return redirect(url_for("signup"))
            if pending_signup["email"] != email:
                flash("회원가입에 입력한 이메일과 Google 계정 이메일이 다릅니다.", "error")
                return redirect(url_for("signup"))

            username = build_unique_username(g.db, email)
            site_role = "teacher" if pending_signup["user_type"] == "teacher" else "student"
            user = User(
                username=username,
                password_hash=generate_password_hash(f"google-auth:{google_sub}"),
                name=pending_signup["name"],
                role=site_role,
                email=email,
                auth_provider="google",
                google_sub=google_sub,
                user_type=pending_signup["user_type"],
                created_at=now(),
            )
            g.db.add(user)
            g.db.commit()
        else:
            user.email = email
            user.google_sub = google_sub
            user.auth_provider = "google"
            if not user.password_hash:
                user.password_hash = generate_password_hash(f"google-auth:{google_sub}")
            if user.auth_provider == "google" and user.user_type == "teacher" and user.role == "admin" and user.username != "admin":
                user.role = "teacher"
            if pending_signup:
                if pending_signup["user_type"] == "teacher" and user.role != "career":
                    user.role = "teacher"
                    user.user_type = "teacher"
                elif pending_signup["user_type"] == "student":
                    user.role = "student"
                    user.user_type = "student"
            if not user.user_type:
                user.user_type = "teacher" if user.role in {"admin", "teacher", "career"} else "student"
            g.db.commit()

        session.clear()
        session["user_id"] = user.id
        session.permanent = True
        flash(f"{user.name}님, Google 로그인에 성공했습니다.", "success")
        return redirect(url_for("classes"))

    @app.route("/logout")
    def logout():
        session.clear()
        flash("로그아웃되었습니다.", "success")
        return redirect(url_for("login"))

    @app.route("/classes", methods=["GET", "POST"])
    @login_required
    def classes():
        if request.method == "POST":
            if g.user.role not in {"admin", "teacher"}:
                abort(403)

            academic_year = int(request.form["academic_year"].strip() or date.today().year)
            grade = int(request.form["grade"].strip())
            class_number = int(request.form["class_number"].strip())
            title = request.form.get("title", "").strip() or f"{academic_year} {grade}?? {class_number}?"
            slug = build_classroom_slug(academic_year, grade, class_number)

            if g.db.scalar(select(Classroom).where(Classroom.slug == slug)):
                flash("?? ?? ??? ??? ????.", "error")
            else:
                classroom = Classroom(
                    slug=slug,
                    title=title,
                    academic_year=academic_year,
                    grade=grade,
                    class_number=class_number,
                    homeroom_teacher_id=g.user.id,
                    archived_at=None,
                    archived_by=None,
                    created_at=now(),
                )
                g.db.add(classroom)
                g.db.flush()
                if get_classroom_membership(g.db, g.user.id, classroom.id) is None:
                    g.db.add(
                        ClassroomMembership(
                            classroom_id=classroom.id,
                            user_id=g.user.id,
                            role="teacher",
                            status="approved",
                            created_at=now(),
                            approved_at=now(),
                            invited_by=g.user.id,
                        )
                    )
                g.db.commit()
                session["classroom_id"] = classroom.id
                flash("?? ????? ??????.", "success")
                return redirect(url_for("dashboard"))

        accessible_classrooms = get_accessible_classrooms(g.db, g.user, archived=False)
        classroom_memberships = {membership.classroom_id: membership for membership in g.db.scalars(select(ClassroomMembership).where(ClassroomMembership.user_id == g.user.id, ClassroomMembership.status == "approved")).all()}
        for classroom in accessible_classrooms:
            classroom.current_membership = classroom_memberships.get(classroom.id)
            classroom.can_archive = can_manage_classroom_archive(g.user, classroom, classroom.current_membership)
            classroom.can_delete = can_delete_classroom(g.user, classroom)

        month_events = list(
            g.db.scalars(
                select(Event)
                .where(Event.event_date >= date.today())
                .order_by(Event.event_date.asc(), Event.created_at.asc())
                .limit(3)
            )
        )
        add_creator_names(month_events)
        today = date.today()
        today_meal_sections = get_meal_for_date(g.db, today)
        today_lunch = pick_representative_meal_section(today_meal_sections, preferred_names=("중식", "점심"))

        return render_template(
            "classes.html",
            accessible_classrooms=accessible_classrooms,
            month_events=month_events,
            today=today,
            today_lunch=today_lunch,
            today_meal_sections=today_meal_sections,
            can_create_classroom=g.user.role in {"admin", "teacher"},
        )

    @app.route("/classes/archived")
    @login_required
    def archived_classes():
        archived_classrooms = get_accessible_classrooms(g.db, g.user, archived=True)
        classroom_memberships = {membership.classroom_id: membership for membership in g.db.scalars(select(ClassroomMembership).where(ClassroomMembership.user_id == g.user.id, ClassroomMembership.status == "approved")).all()}
        for classroom in archived_classrooms:
            classroom.current_membership = classroom_memberships.get(classroom.id)
            classroom.can_archive = can_manage_classroom_archive(g.user, classroom, classroom.current_membership)
            classroom.can_delete = can_delete_classroom(g.user, classroom)

        return render_template("archived_classes.html", archived_classrooms=archived_classrooms)

    @app.route("/c/<slug>")
    @login_required
    def open_classroom(slug):
        classroom = g.db.scalar(select(Classroom).where(Classroom.slug == slug))
        if classroom is None:
            abort(404)

        membership = get_classroom_membership(g.db, g.user.id, classroom.id)
        if can_access_classroom(g.user, classroom, membership):
            session["classroom_id"] = classroom.id
            if classroom.archived_at:
                flash("? ??? ?? ?? ?????. ???? ???? ??? ???.", "error")
                return redirect(url_for("classes"))
            return redirect(url_for("dashboard"))

        return render_template("classroom_join.html", classroom=classroom, membership=membership)

    @app.route("/c/<slug>/join", methods=["POST"])
    @login_required
    def join_classroom(slug):
        classroom = g.db.scalar(select(Classroom).where(Classroom.slug == slug))
        if classroom is None:
            abort(404)

        membership = g.db.scalar(
            select(ClassroomMembership).where(
                ClassroomMembership.classroom_id == classroom.id,
                ClassroomMembership.user_id == g.user.id,
            )
        )
        if can_access_classroom(g.user, classroom, membership):
            session["classroom_id"] = classroom.id
            return redirect(url_for("dashboard"))
        if membership:
            flash("?? ?? ?? ?? ?? ?????.", "error")
            return redirect(url_for("open_classroom", slug=slug))

        g.db.add(
            ClassroomMembership(
                classroom_id=classroom.id,
                user_id=g.user.id,
                role="student",
                status="pending",
                created_at=now(),
            )
        )
        g.db.commit()
        flash("?? ?? ??? ?????. ?? ?? ? ??? ? ????.", "success")
        return redirect(url_for("classes"))

    @app.route("/classes/<int:classroom_id>/members", methods=["GET", "POST"])
    @login_required
    def classroom_members(classroom_id):
        classroom = g.db.get(Classroom, classroom_id)
        if classroom is None:
            abort(404)
        if not can_manage_classroom_members(g.user, classroom):
            abort(403)

        if request.method == "POST":
            action = request.form.get("action")
            membership = g.db.get(ClassroomMembership, int(request.form["membership_id"]))
            if membership is None or membership.classroom_id != classroom.id:
                abort(404)

            if action == "approve":
                membership.status = "approved"
                membership.approved_at = now()
                if membership.role == "teacher":
                    membership.user.role = "admin"
                    membership.user.user_type = "teacher"
            elif action == "reject":
                g.db.delete(membership)
            elif action == "role":
                new_role = request.form["role"].strip()
                if new_role in CLASS_ROLE_LABELS:
                    membership.role = new_role
            g.db.commit()
            flash("?? ??? ??? ????????.", "success")
            return redirect(url_for("classroom_members", classroom_id=classroom.id))

        memberships = list(
            g.db.scalars(
                select(ClassroomMembership).where(ClassroomMembership.classroom_id == classroom.id).order_by(ClassroomMembership.created_at.asc())
            )
        )
        add_membership_user_info(memberships)
        return render_template("classroom_members.html", classroom=classroom, memberships=memberships)

    @app.route("/classes/<int:classroom_id>/archive", methods=["POST"])
    @login_required
    def archive_classroom(classroom_id):
        classroom = g.db.get(Classroom, classroom_id)
        if classroom is None:
            abort(404)
        membership = get_classroom_membership(g.db, g.user.id, classroom.id)
        if not can_manage_classroom_archive(g.user, classroom, membership):
            abort(403)
        classroom.archived_at = now()
        classroom.archived_by = g.user.id
        if session.get("classroom_id") == classroom.id:
            session.pop("classroom_id", None)
        g.db.commit()
        flash("??? ??????.", "success")
        return redirect(url_for("classes"))

    @app.route("/classes/<int:classroom_id>/restore", methods=["POST"])
    @login_required
    def restore_classroom(classroom_id):
        classroom = g.db.get(Classroom, classroom_id)
        if classroom is None:
            abort(404)
        membership = get_classroom_membership(g.db, g.user.id, classroom.id)
        if not can_manage_classroom_archive(g.user, classroom, membership):
            abort(403)
        classroom.archived_at = None
        classroom.archived_by = None
        g.db.commit()
        flash("??? ?? ??????.", "success")
        return redirect(url_for("classes"))

    @app.route("/classes/<int:classroom_id>/delete", methods=["POST"])
    @login_required
    def delete_classroom(classroom_id):
        classroom = g.db.get(Classroom, classroom_id)
        if classroom is None:
            abort(404)
        if not can_delete_classroom(g.user, classroom):
            abort(403)

        for model in (Event, EmploymentPost, Portfolio, Rule, Penalty, Announcement, Assignment):
            for row in g.db.scalars(select(model).where(model.classroom_id == classroom.id)).all():
                g.db.delete(row)
        for membership in g.db.scalars(select(ClassroomMembership).where(ClassroomMembership.classroom_id == classroom.id)).all():
            g.db.delete(membership)
        if session.get("classroom_id") == classroom.id:
            session.pop("classroom_id", None)
        g.db.delete(classroom)
        g.db.commit()
        flash("??? ??????.", "success")
        return redirect(url_for("classes"))

    @app.route("/dashboard")
    @login_required
    @classroom_required
    def dashboard():
        dashboard_month_param = request.args.get("dashboard_month")
        dashboard_month = parse_month(dashboard_month_param) if dashboard_month_param else date.today().replace(day=1)
        dashboard_month_start = dashboard_month.replace(day=1)
        dashboard_month_end = date(
            dashboard_month.year,
            dashboard_month.month,
            calendar.monthrange(dashboard_month.year, dashboard_month.month)[1],
        )
        dashboard_month_end_exclusive = datetime.combine(dashboard_month_end + timedelta(days=1), datetime.min.time())

        upcoming_events = list(
            g.db.scalars(
                select(Event)
                .where(Event.classroom_id == g.classroom.id, Event.event_date >= date.today())
                .order_by(Event.event_date.asc())
                .limit(5)
            )
        )
        add_creator_names(upcoming_events)
        urgent_events = [event for event in upcoming_events if (event.event_date - date.today()).days <= 14]
        monthly_events = list(
            g.db.scalars(
                select(Event)
                .where(
                    Event.classroom_id == g.classroom.id,
                    Event.event_date >= dashboard_month_start,
                    Event.event_date <= dashboard_month_end,
                )
                .order_by(Event.event_date.asc(), Event.created_at.asc())
            )
        )
        add_creator_names(monthly_events)

        recent_posts = list(
            g.db.scalars(
                select(EmploymentPost)
                .where(EmploymentPost.classroom_id == g.classroom.id)
                .order_by(EmploymentPost.created_at.desc())
                .limit(3)
            )
        )
        add_creator_names(recent_posts)
        monthly_employment_posts = list(
            g.db.scalars(
                select(EmploymentPost)
                .where(
                    EmploymentPost.classroom_id == g.classroom.id,
                    EmploymentPost.created_at >= datetime.combine(dashboard_month_start, datetime.min.time()),
                    EmploymentPost.created_at < dashboard_month_end_exclusive,
                )
                .order_by(EmploymentPost.created_at.asc())
            )
        )
        add_creator_names(monthly_employment_posts)

        announcements = list(
            g.db.scalars(
                select(Announcement)
                .where(Announcement.classroom_id == g.classroom.id)
                .order_by(Announcement.created_at.desc())
                .limit(5)
            )
        )
        add_creator_names(announcements)

        assignments = list(
            g.db.scalars(
                select(Assignment)
                .where(Assignment.classroom_id == g.classroom.id)
                .order_by(Assignment.due_at.asc().nullslast(), Assignment.created_at.desc())
                .limit(4)
            )
        )
        add_creator_names(assignments)
        monthly_assignments = list(
            g.db.scalars(
                select(Assignment)
                .where(
                    Assignment.classroom_id == g.classroom.id,
                    Assignment.due_at.is_not(None),
                    Assignment.due_at >= datetime.combine(dashboard_month_start, datetime.min.time()),
                    Assignment.due_at < dashboard_month_end_exclusive,
                )
                .order_by(Assignment.due_at.asc(), Assignment.created_at.asc())
            )
        )
        add_creator_names(monthly_assignments)

        current_week = week_start_for(date.today())
        penalties = list(
            g.db.scalars(
                select(Penalty).where(Penalty.week_start == current_week).order_by(Penalty.created_at.desc())
                .where(Penalty.classroom_id == g.classroom.id)
            )
        )
        add_creator_names(penalties)

        portfolio_count = (
            g.db.scalar(select(func.count()).select_from(Portfolio).where(Portfolio.classroom_id == g.classroom.id)) or 0
        )
        student_portfolio_count = (
            g.db.scalar(
                select(func.count())
                .select_from(Portfolio)
                .where(Portfolio.student_id == g.user.id, Portfolio.classroom_id == g.classroom.id)
            )
            or 0
        )
        dashboard_items = build_dashboard_calendar_items(monthly_events, monthly_assignments, monthly_employment_posts)
        dashboard_calendar, dashboard_item_map = build_dashboard_calendar(dashboard_month, dashboard_items)
        focused_date = parse_focus_date(request.args.get("focus_date"), dashboard_month)
        if focused_date is None:
            if dashboard_month_start <= date.today() <= dashboard_month_end:
                focused_date = date.today()
            elif dashboard_items:
                focused_date = dashboard_items[0]["date"]
        focused_items = dashboard_item_map.get(focused_date.isoformat(), []) if focused_date else []

        return render_template(
            "dashboard.html",
            upcoming_events=upcoming_events,
            urgent_events=urgent_events,
            recent_posts=recent_posts,
            announcements=announcements,
            assignments=assignments,
            penalties=penalties,
            portfolio_count=portfolio_count,
            student_portfolio_count=student_portfolio_count,
            dashboard_month=dashboard_month,
            dashboard_calendar=dashboard_calendar,
            dashboard_focused_date=focused_date,
            dashboard_focused_items=focused_items,
            prev_dashboard_month=(dashboard_month_start - timedelta(days=1)).replace(day=1),
            next_dashboard_month=(dashboard_month_end + timedelta(days=1)).replace(day=1),
            can_view_all=has_role("admin", "teacher"),
            can_manage_announcements=has_role("admin", "teacher"),
        )

    @app.route("/announcements", methods=["POST"])
    @login_required
    @classroom_required
    @roles_required("admin", "teacher")
    def create_announcement():
        title = request.form["title"].strip()
        content = request.form["content"].strip()
        if not title or not content:
            flash("공지 제목과 내용을 입력해 주세요.", "error")
        else:
            g.db.add(
                Announcement(
                    title=title,
                    content=content,
                    created_by=g.user.id,
                    classroom_id=g.classroom.id,
                    created_at=now(),
                )
            )
            g.db.commit()
            flash("공지사항이 등록되었습니다.", "success")
        return redirect(url_for("dashboard"))

    @app.route("/announcements/<int:announcement_id>/delete", methods=["POST"])
    @login_required
    @classroom_required
    @roles_required("admin", "teacher")
    def delete_announcement(announcement_id):
        announcement = g.db.get(Announcement, announcement_id)
        if announcement and announcement.classroom_id == g.classroom.id:
            g.db.delete(announcement)
            g.db.commit()
        flash("공지사항을 삭제했습니다.", "success")
        return redirect(url_for("dashboard"))

    @app.route("/schedule", methods=["GET", "POST"])
    @login_required
    @classroom_required
    def schedule():
        month_param = request.args.get("month")
        month_date = parse_month(month_param) if month_param else date.today().replace(day=1)
        settings = load_settings(g.db)
        schedule_source = normalize_schedule_source(settings.get("schedule_source", "pdf"))
        if request.method == "POST":
            require_roles("admin", "teacher")
            form_type = request.form.get("form_type", "manual_event")
            if form_type == "manual_event":
                title = request.form["title"].strip()
                event_date_raw = request.form["event_date"].strip()
                description = request.form["description"].strip()
                if not title or not event_date_raw:
                    flash("일정 제목과 날짜는 필수입니다.", "error")
                else:
                    g.db.add(
                        Event(
                            title=title,
                            description=description,
                            event_date=date.fromisoformat(event_date_raw),
                            created_by=g.user.id,
                            classroom_id=g.classroom.id,
                            created_at=now(),
                        )
                    )
                    g.db.commit()
                    flash("학사 일정이 추가되었습니다.", "success")
                    return redirect(url_for("schedule", month=month_date.strftime("%Y-%m")))

            elif form_type == "import_pdf":
                pdf_file = request.files.get("schedule_pdf")
                academic_year = parse_year(request.form.get("academic_year", ""))
                replace_existing = request.form.get("replace_existing") == "1"

                if pdf_file is None or not pdf_file.filename:
                    flash("불러올 학사일정 PDF를 선택해 주세요.", "error")
                else:
                    try:
                        imported_events, academic_year = parse_schedule_pdf(pdf_file, academic_year=academic_year)
                    except ValueError as error:
                        flash(str(error), "error")
                    else:
                        summary = import_schedule_events(
                            g.db,
                            imported_events,
                            created_by=g.user.id,
                            classroom_id=g.classroom.id,
                            replace_existing=replace_existing,
                        )
                        flash(build_import_message("PDF", summary, academic_year=academic_year), "success")
                        return redirect(url_for("schedule", month=summary["focus_month"].strftime("%Y-%m")))

            elif form_type == "import_neis":
                start_date_raw = request.form.get("start_date", "").strip()
                end_date_raw = request.form.get("end_date", "").strip()
                replace_existing = request.form.get("replace_existing") == "1"

                if not start_date_raw or not end_date_raw:
                    flash("불러올 기간의 시작일과 종료일을 입력해 주세요.", "error")
                else:
                    start_date = date.fromisoformat(start_date_raw)
                    end_date = date.fromisoformat(end_date_raw)
                    if end_date < start_date:
                        flash("종료일은 시작일보다 빠를 수 없습니다.", "error")
                    else:
                        try:
                            imported_events = load_neis_schedule(
                                office_code=settings.get("office_code", "").strip(),
                                school_code=settings.get("school_code", "").strip(),
                                start_date=start_date,
                                end_date=end_date,
                                api_key=get_neis_api_key(),
                            )
                        except ValueError as error:
                            flash(str(error), "error")
                        else:
                            summary = import_schedule_events(
                                g.db,
                                imported_events,
                                created_by=g.user.id,
                                classroom_id=g.classroom.id,
                                replace_existing=replace_existing,
                            )
                            flash(build_import_message("NEIS", summary), "success")
                            return redirect(url_for("schedule", month=summary["focus_month"].strftime("%Y-%m")))

        month_start = month_date.replace(day=1)
        month_end = date(month_date.year, month_date.month, calendar.monthrange(month_date.year, month_date.month)[1])
        month_events = list(
            g.db.scalars(
                select(Event)
                .where(
                    Event.classroom_id == g.classroom.id,
                    Event.event_date >= month_start,
                    Event.event_date <= month_end,
                )
                .order_by(Event.event_date.asc())
            )
        )
        add_creator_names(month_events)
        upcoming = list(
            g.db.scalars(
                select(Event)
                .where(Event.classroom_id == g.classroom.id, Event.event_date >= date.today())
                .order_by(Event.event_date.asc())
                .limit(8)
            )
        )
        add_creator_names(upcoming)
        active_year = current_academic_year(month_date)

        return render_template(
            "schedule.html",
            month_date=month_date,
            month_grid=build_month_grid(month_date, month_events),
            events=month_events,
            upcoming=upcoming,
            schedule_source=schedule_source,
            schedule_source_label=dict(SCHEDULE_SOURCE_OPTIONS).get(schedule_source, "PDF 자동 추출"),
            default_academic_year=active_year,
            default_import_start=academic_year_start(active_year),
            default_import_end=academic_year_end(active_year),
            prev_month=(month_date - timedelta(days=1)).replace(day=1),
            next_month=(month_end + timedelta(days=1)).replace(day=1),
            can_manage_schedule=has_role("admin", "teacher"),
        )

    @app.route("/schedule/<int:event_id>/edit", methods=["GET", "POST"])
    @login_required
    @classroom_required
    @roles_required("admin", "teacher")
    def edit_event(event_id):
        event = g.db.get(Event, event_id)
        if event is None or event.classroom_id != g.classroom.id:
            abort(404)

        if request.method == "POST":
            title = request.form["title"].strip()
            event_date_raw = request.form["event_date"].strip()
            description = request.form["description"].strip()

            if not title or not event_date_raw:
                flash("일정 제목과 날짜는 필수입니다.", "error")
            else:
                event.title = title
                event.event_date = date.fromisoformat(event_date_raw)
                event.description = description
                g.db.commit()
                flash("일정을 수정했습니다.", "success")
                return redirect(url_for("schedule", month=event.event_date.strftime("%Y-%m")))

        return render_template("event_edit.html", event=event)

    @app.route("/schedule/<int:event_id>/delete", methods=["POST"])
    @login_required
    @classroom_required
    @roles_required("admin", "teacher")
    def delete_event(event_id):
        event = g.db.get(Event, event_id)
        if event and event.classroom_id == g.classroom.id:
            redirect_month = event.event_date.strftime("%Y-%m")
            g.db.delete(event)
            g.db.commit()
            flash("일정을 삭제했습니다.", "success")
            return redirect(url_for("schedule", month=redirect_month))
        flash("삭제할 일정이 없습니다.", "error")
        return redirect(url_for("schedule"))

    @app.route("/employment", methods=["GET", "POST"])
    @login_required
    @classroom_required
    def employment():
        if request.method == "POST":
            require_roles("admin", "teacher", "career")
            title = request.form["title"].strip()
            company = request.form["company"].strip()
            content = request.form["content"].strip()
            url = request.form["url"].strip()
            if not title or not company or not content:
                flash("채용명, 기업명, 내용을 모두 입력해 주세요.", "error")
            else:
                g.db.add(
                    EmploymentPost(
                        title=title,
                        company=company,
                        content=content,
                        url=url,
                        created_by=g.user.id,
                        classroom_id=g.classroom.id,
                        created_at=now(),
                    )
                )
                g.db.commit()
                flash("취업 정보가 등록되었습니다.", "success")
                return redirect(url_for("employment"))

        posts = list(
            g.db.scalars(
                select(EmploymentPost)
                .where(EmploymentPost.classroom_id == g.classroom.id)
                .order_by(EmploymentPost.created_at.desc())
            )
        )
        add_creator_names(posts)
        return render_template("employment.html", posts=posts, can_manage_employment=has_role("admin", "teacher", "career"))

    @app.route("/employment/<int:post_id>/delete", methods=["POST"])
    @login_required
    @classroom_required
    @roles_required("admin", "teacher", "career")
    def delete_employment(post_id):
        post = g.db.get(EmploymentPost, post_id)
        if post and post.classroom_id == g.classroom.id:
            g.db.delete(post)
            g.db.commit()
        flash("취업 정보를 삭제했습니다.", "success")
        return redirect(url_for("employment"))

    @app.route("/meals")
    @login_required
    @classroom_required
    def meals():
        offset = int(request.args.get("offset", "0"))
        week_start = week_start_for(date.today()) + timedelta(days=offset * 7)
        force_refresh = request.args.get("refresh") == "1" and has_role("admin", "teacher")
        meal_entries = []
        for day_index in range(5):
            meal_date = week_start + timedelta(days=day_index)
            meal_entries.append({"date": meal_date, "sections": get_meal_for_date(g.db, meal_date, force_refresh)})

        return render_template(
            "meals.html",
            meal_entries=meal_entries,
            week_start=week_start,
            current_offset=offset,
            prev_offset=offset - 1,
            next_offset=offset + 1,
            can_refresh_meals=has_role("admin", "teacher"),
        )

    @app.route("/assignments", methods=["GET", "POST"])
    @login_required
    @classroom_required
    def assignments():
        if request.method == "POST":
            require_roles("admin", "teacher")
            title = request.form["title"].strip()
            description = request.form["description"].strip()
            due_at_raw = request.form["due_at"].strip()

            if not title:
                flash("과제 제목을 입력해 주세요.", "error")
            else:
                due_at = datetime.fromisoformat(due_at_raw) if due_at_raw else None
                g.db.add(
                    Assignment(
                        title=title,
                        description=description,
                        due_at=due_at,
                        created_by=g.user.id,
                        classroom_id=g.classroom.id,
                        created_at=now(),
                    )
                )
                g.db.commit()
                flash("과제가 등록되었습니다.", "success")
                return redirect(url_for("assignments"))

        assignment_rows = list(
            g.db.scalars(
                select(Assignment)
                .where(Assignment.classroom_id == g.classroom.id)
                .order_by(Assignment.due_at.asc().nullslast(), Assignment.created_at.desc())
            )
        )
        add_creator_names(assignment_rows)
        return render_template(
            "assignments.html",
            assignments=assignment_rows,
            can_manage_assignments=has_role("admin", "teacher"),
        )

    @app.route("/assignments/<int:assignment_id>/delete", methods=["POST"])
    @login_required
    @classroom_required
    @roles_required("admin", "teacher")
    def delete_assignment(assignment_id):
        assignment = g.db.get(Assignment, assignment_id)
        if assignment and assignment.classroom_id == g.classroom.id:
            g.db.delete(assignment)
            g.db.commit()
        flash("과제를 삭제했습니다.", "success")
        return redirect(url_for("assignments"))

    @app.route("/portfolios", methods=["GET", "POST"])
    @login_required
    @classroom_required
    def portfolios():
        if request.method == "POST":
            require_roles("student")
            title = request.form["title"].strip()
            summary = request.form["summary"].strip()
            content = request.form["content"].strip()
            link = request.form["link"].strip()
            if not title or not content:
                flash("포트폴리오 제목과 설명은 필수입니다.", "error")
            else:
                g.db.add(
                    Portfolio(
                        student_id=g.user.id,
                        title=title,
                        summary=summary,
                        content=content,
                        link=link,
                        classroom_id=g.classroom.id,
                        updated_at=now(),
                    )
                )
                g.db.commit()
                flash("포트폴리오가 등록되었습니다.", "success")
                return redirect(url_for("portfolios"))

        stmt = select(Portfolio).order_by(Portfolio.updated_at.desc())
        if not has_role("admin", "teacher"):
            stmt = stmt.where(Portfolio.student_id == g.user.id)
        stmt = stmt.where(Portfolio.classroom_id == g.classroom.id)
        portfolio_rows = list(g.db.scalars(stmt))
        add_student_info(portfolio_rows)

        return render_template(
            "portfolios.html",
            portfolios=portfolio_rows,
            can_submit_portfolio=has_role("student"),
            can_view_all=has_role("admin", "teacher"),
        )

    @app.route("/portfolios/<int:portfolio_id>/delete", methods=["POST"])
    @login_required
    @classroom_required
    def delete_portfolio(portfolio_id):
        portfolio = g.db.get(Portfolio, portfolio_id)
        if not portfolio or portfolio.classroom_id != g.classroom.id:
            abort(404)
        if not (has_role("admin") or portfolio.student_id == g.user.id):
            abort(403)
        g.db.delete(portfolio)
        g.db.commit()
        flash("포트폴리오를 삭제했습니다.", "success")
        return redirect(url_for("portfolios"))

    @app.route("/rules", methods=["GET", "POST"])
    @login_required
    @classroom_required
    def rules():
        if request.method == "POST":
            require_roles("admin", "teacher")
            content = request.form["content"].strip()
            if not content:
                flash("규칙 내용을 입력해 주세요.", "error")
            else:
                next_position = (
                    g.db.scalar(select(func.max(Rule.position)).where(Rule.classroom_id == g.classroom.id)) or 0
                ) + 1
                g.db.add(Rule(content=content, position=next_position, classroom_id=g.classroom.id))
                g.db.commit()
                flash("학급 규칙이 추가되었습니다.", "success")
                return redirect(url_for("rules"))

        rules_rows = list(
            g.db.scalars(
                select(Rule).where(Rule.classroom_id == g.classroom.id).order_by(Rule.position.asc(), Rule.id.asc())
            )
        )
        return render_template("rules.html", rules=rules_rows, can_manage_rules=has_role("admin", "teacher"))

    @app.route("/rules/<int:rule_id>/delete", methods=["POST"])
    @login_required
    @classroom_required
    @roles_required("admin", "teacher")
    def delete_rule(rule_id):
        rule = g.db.get(Rule, rule_id)
        if rule and rule.classroom_id == g.classroom.id:
            g.db.delete(rule)
            g.db.commit()
        flash("규칙을 삭제했습니다.", "success")
        return redirect(url_for("rules"))

    @app.route("/penalties", methods=["GET", "POST"])
    @login_required
    @classroom_required
    def penalties():
        week_offset = int(request.args.get("offset", "0"))
        current_week = week_start_for(date.today()) + timedelta(days=week_offset * 7)
        if request.method == "POST":
            require_roles("admin", "teacher")
            student_name = request.form["student_name"].strip()
            reason = request.form["reason"].strip()
            if not student_name or not reason:
                flash("학생 이름과 사유를 입력해 주세요.", "error")
            else:
                g.db.add(
                    Penalty(
                        student_name=student_name,
                        reason=reason,
                        week_start=date.fromisoformat(request.form["week_start"].strip() or current_week.isoformat()),
                        created_by=g.user.id,
                        classroom_id=g.classroom.id,
                        created_at=now(),
                    )
                )
                g.db.commit()
                flash("패널티 내역이 등록되었습니다.", "success")
                return redirect(url_for("penalties", offset=week_offset))

        penalty_rows = list(
            g.db.scalars(
                select(Penalty).where(Penalty.week_start == current_week).order_by(Penalty.created_at.desc())
                .where(Penalty.classroom_id == g.classroom.id)
            )
        )
        add_creator_names(penalty_rows)
        return render_template(
            "penalties.html",
            penalties=penalty_rows,
            current_week=current_week,
            prev_offset=week_offset - 1,
            next_offset=week_offset + 1,
            can_manage_penalties=has_role("admin", "teacher"),
        )

    @app.route("/penalties/<int:penalty_id>/delete", methods=["POST"])
    @login_required
    @classroom_required
    @roles_required("admin", "teacher")
    def delete_penalty(penalty_id):
        penalty = g.db.get(Penalty, penalty_id)
        if penalty and penalty.classroom_id == g.classroom.id:
            g.db.delete(penalty)
            g.db.commit()
        flash("패널티 내역을 삭제했습니다.", "success")
        return redirect(url_for("penalties"))

    @app.route("/admin", methods=["GET", "POST"])
    @login_required
    @roles_required("admin")
    def admin():
        if request.method == "POST":
            form_type = request.form.get("form_type")
            if form_type == "settings":
                save_setting(g.db, "school_name", request.form["school_name"].strip() or "학급 운영 홈")
                save_setting(g.db, "class_name", request.form["class_name"].strip() or "3학년 1반")
                save_setting(g.db, "office_code", request.form["office_code"].strip())
                save_setting(g.db, "office_name", request.form.get("office_name", "").strip())
                save_setting(g.db, "school_code", request.form["school_code"].strip())
                save_setting(g.db, "school_display_name", request.form.get("selected_school_name", "").strip())
                save_setting(
                    g.db,
                    "schedule_source",
                    normalize_schedule_source(request.form.get("schedule_source", "pdf")),
                )
                g.db.commit()
                flash("관리자 설정을 저장했습니다.", "success")
            elif form_type == "user":
                username = request.form["username"].strip()
                password = request.form["password"].strip()
                name = request.form["name"].strip()
                role = request.form["role"].strip()
                duplicate = g.db.scalar(select(User).where(User.username == username))
                if not username or not password or not name:
                    flash("사용자 정보가 부족합니다.", "error")
                elif role not in ROLE_LABELS:
                    flash("유효하지 않은 권한입니다.", "error")
                elif duplicate:
                    flash("이미 사용 중인 아이디입니다.", "error")
                else:
                    g.db.add(
                        User(
                            username=username,
                            password_hash=generate_password_hash(password),
                            name=name,
                            role=role,
                            created_at=now(),
                        )
                    )
                    g.db.commit()
                    flash("사용자를 추가했습니다.", "success")
            return redirect(url_for("admin"))

        users = list(g.db.scalars(select(User).order_by(User.created_at.asc())))
        return render_template(
            "admin.html",
            users=users,
            settings=load_settings(g.db),
            office_options=OFFICE_OPTIONS,
            schedule_source_options=SCHEDULE_SOURCE_OPTIONS,
        )

    @app.route("/admin/api/schools")
    @login_required
    @roles_required("admin")
    def search_schools_api():
        office_code = request.args.get("office_code", "").strip().upper()
        query = request.args.get("query", "").strip()

        if not office_code:
            return jsonify({"schools": [], "message": "교육청을 먼저 선택해 주세요."}), 400
        if len(query) < 2:
            return jsonify({"schools": [], "message": "학교명은 2글자 이상 입력해 주세요."}), 400

        settings = load_settings(g.db)
        schools = search_schools(
            office_code=office_code,
            school_name=query,
            api_key=get_neis_api_key(),
        )
        limited = get_neis_api_key() == "sample"
        message = ""
        if limited and schools:
            message = "현재는 sample key 상태라 샘플 결과만 보입니다. 정확한 학교 검색은 NEIS 인증키를 입력해 주세요."
        elif limited and not schools:
            message = "sample key는 샘플 5건만 제공되어 실제 학교가 검색되지 않을 수 있습니다. NEIS 인증키를 입력해 주세요."
        elif not schools:
            message = "검색 결과가 없습니다. 학교명 일부만 입력해 다시 시도해 보세요."
        return jsonify({"schools": schools, "message": message})

    return app


def get_database_url():
    database_url = os.getenv("DATABASE_URL", "").strip()
    if database_url:
        return database_url
    DEFAULT_SQLITE_PATH.parent.mkdir(parents=True, exist_ok=True)
    return f"sqlite:///{DEFAULT_SQLITE_PATH.as_posix()}"


def ensure_schema_columns(engine):
    inspector = inspect(engine)
    existing_tables = set(inspector.get_table_names())
    column_map = {
        "users": {
            "email": "VARCHAR(255) NOT NULL DEFAULT ''",
            "auth_provider": "VARCHAR(50) NOT NULL DEFAULT 'local'",
            "google_sub": "VARCHAR(255) NOT NULL DEFAULT ''",
            "user_type": "VARCHAR(20) NOT NULL DEFAULT 'student'",
        },
        "classrooms": {
            "archived_at": "DATETIME",
            "archived_by": "INTEGER",
        },
        "events": {"classroom_id": "INTEGER"},
        "employment_posts": {"classroom_id": "INTEGER"},
        "portfolios": {"classroom_id": "INTEGER"},
        "rules": {"classroom_id": "INTEGER"},
        "penalties": {"classroom_id": "INTEGER"},
        "announcements": {"classroom_id": "INTEGER"},
        "assignments": {"classroom_id": "INTEGER"},
    }

    with engine.begin() as connection:
        for table_name, columns in column_map.items():
            if table_name not in existing_tables:
                continue
            existing_columns = {column["name"] for column in inspector.get_columns(table_name)}
            for column_name, sql_type in columns.items():
                if column_name in existing_columns:
                    continue
                connection.execute(text(f"ALTER TABLE {table_name} ADD COLUMN {column_name} {sql_type}"))


def ensure_default_classroom_data(db: Session):
    classroom_count = db.scalar(select(func.count()).select_from(Classroom)) or 0
    if classroom_count == 0:
        teacher = db.scalar(select(User).where(User.role == "admin").order_by(User.created_at.asc()))
        if teacher is None:
            return
        settings = load_settings(db)
        academic_year = current_academic_year()
        classroom = Classroom(
            slug=build_classroom_slug(academic_year, 3, 1),
            title=settings.get("class_name") or f"{academic_year} 3학년 1반",
            academic_year=academic_year,
            grade=3,
            class_number=1,
            homeroom_teacher_id=teacher.id,
            created_at=now(),
        )
        db.add(classroom)
        db.flush()
        users = list(db.scalars(select(User).order_by(User.created_at.asc())))
        for user in users:
            membership_role = "student"
            membership_status = "approved"
            invited_by = teacher.id
            approved_at = now()
            if user.role == "admin":
                membership_role = "teacher"
            elif user.role == "career":
                membership_role = "career"
            db.add(
                ClassroomMembership(
                    classroom_id=classroom.id,
                    user_id=user.id,
                    role=membership_role,
                    status=membership_status,
                    created_at=now(),
                    approved_at=approved_at,
                    invited_by=invited_by,
                )
            )
        db.flush()

    default_classroom = db.scalar(select(Classroom).order_by(Classroom.created_at.asc()))
    if default_classroom is None:
        db.commit()
        return

    memberships = list(db.scalars(select(ClassroomMembership)))
    existing_pairs = {(membership.classroom_id, membership.user_id) for membership in memberships}
    teacher_id = default_classroom.homeroom_teacher_id
    now_value = now()

    users = list(db.scalars(select(User)))
    for user in users:
        if any(pair[1] == user.id for pair in existing_pairs):
            continue
        membership_role = "student"
        if user.role == "admin":
            membership_role = "teacher"
        elif user.role == "career":
            membership_role = "career"
        db.add(
            ClassroomMembership(
                classroom_id=default_classroom.id,
                user_id=user.id,
                role=membership_role,
                status="approved",
                created_at=now_value,
                approved_at=now_value,
                invited_by=teacher_id,
            )
        )

    content_models = [Event, EmploymentPost, Portfolio, Rule, Penalty, Announcement, Assignment]
    for model in content_models:
        rows = list(db.scalars(select(model).where(model.classroom_id.is_(None))))
        for row in rows:
            row.classroom_id = default_classroom.id

    db.commit()


def ensure_database(engine, session_local):
    ensure_schema_columns(engine)
    Base.metadata.create_all(engine)
    with session_local() as db:
        user_count = db.scalar(select(func.count()).select_from(User)) or 0
        if user_count == 0:
            seed_demo_data(db)
        else:
            ensure_default_classroom_data(db)


def seed_demo_data(db: Session):
    timestamp = now()
    monday = week_start_for(date.today())
    today = date.today()
    users = [
        User(username="admin", password_hash=generate_password_hash("admin1234"), name="???", role="admin", email="admin@e-mirim.hs.kr", auth_provider="local", user_type="teacher", created_at=timestamp),
        User(username="teacher", password_hash=generate_password_hash("teacher1234"), name="담임교사", role="teacher", email="teacher@e-mirim.hs.kr", auth_provider="local", user_type="teacher", created_at=timestamp),
        User(username="career", password_hash=generate_password_hash("career1234"), name="????", role="career", email="career@e-mirim.hs.kr", auth_provider="local", user_type="teacher", created_at=timestamp),
        User(username="student1", password_hash=generate_password_hash("student1234"), name="???", role="student", email="student1@e-mirim.hs.kr", auth_provider="local", user_type="student", created_at=timestamp),
        User(username="student2", password_hash=generate_password_hash("student1234"), name="???", role="student", email="student2@e-mirim.hs.kr", auth_provider="local", user_type="student", created_at=timestamp),
    ]
    db.add_all(users)
    db.flush()

    admin = next(user for user in users if user.username == "admin")
    teacher = next(user for user in users if user.username == "teacher")
    career = next(user for user in users if user.username == "career")
    student = next(user for user in users if user.username == "student1")
    student2 = next(user for user in users if user.username == "student2")

    classroom = Classroom(
        slug=build_classroom_slug(today.year, 3, 1),
        title=f"{today.year} 3?? 1?",
        academic_year=today.year,
        grade=3,
        class_number=1,
        homeroom_teacher_id=teacher.id,
        created_at=timestamp,
    )
    db.add(classroom)
    db.flush()
    db.add_all(
        [
            ClassroomMembership(classroom_id=classroom.id, user_id=teacher.id, role="teacher", status="approved", created_at=timestamp, approved_at=timestamp, invited_by=teacher.id),
            ClassroomMembership(classroom_id=classroom.id, user_id=admin.id, role="teacher", status="approved", created_at=timestamp, approved_at=timestamp, invited_by=teacher.id),
            ClassroomMembership(classroom_id=classroom.id, user_id=career.id, role="career", status="approved", created_at=timestamp, approved_at=timestamp, invited_by=teacher.id),
            ClassroomMembership(classroom_id=classroom.id, user_id=student.id, role="student", status="approved", created_at=timestamp, approved_at=timestamp, invited_by=teacher.id),
            ClassroomMembership(classroom_id=classroom.id, user_id=student2.id, role="student", status="approved", created_at=timestamp, approved_at=timestamp, invited_by=teacher.id),
        ]
    )

    db.add_all(
        [
            Event(title="????", description="?? ? ???? ?????.", event_date=today + timedelta(days=3), created_by=teacher.id, classroom_id=classroom.id, created_at=timestamp),
            Event(title="??? ???", description="?? ?? ?? ?? ???", event_date=today + timedelta(days=8), created_by=teacher.id, classroom_id=classroom.id, created_at=timestamp),
            Event(title="??????", description="?? ?? ??", event_date=today + timedelta(days=15), created_by=teacher.id, classroom_id=classroom.id, created_at=timestamp),
            EmploymentPost(title="??? ?? ??", company="????", content="????? ?? ??, HTML/CSS/JS ??? ??", url="https://example.com/jobs/web", created_by=career.id, classroom_id=classroom.id, created_at=timestamp),
            EmploymentPost(title="UI ???? ??", company="??????", content="Figma ?? ??, 4? ? ?? ??", url="https://example.com/jobs/design", created_by=career.id, classroom_id=classroom.id, created_at=timestamp),
            Assignment(title="????? 1? ??", description="?? ???? ??? ?? 2?? ???? ???", due_at=timestamp + timedelta(days=5), created_by=teacher.id, classroom_id=classroom.id, created_at=timestamp),
            Portfolio(student_id=student.id, title="????? ?????", summary="??? ? ???? 3? ??", content="HTML, CSS, JavaScript ??? ??? ????? ? ???? ?? ??? ??????.", link="https://portfolio.example.com/student1", classroom_id=classroom.id, updated_at=timestamp),
            Penalty(student_name="???", reason="?? 2?", week_start=monday, created_by=teacher.id, classroom_id=classroom.id, created_at=timestamp),
            Penalty(student_name="???", reason="?? ???", week_start=monday, created_by=teacher.id, classroom_id=classroom.id, created_at=timestamp),
            Announcement(title="?? ? ??", content="????? 1? ??? ???? ?????.", created_by=teacher.id, classroom_id=classroom.id, created_at=timestamp),
            Announcement(title="?? ?? ??", content="??? ?? ??? ????? ??? ???.", created_by=teacher.id, classroom_id=classroom.id, created_at=timestamp),
        ]
    )
    db.add_all(
        [
            Rule(content="?? ?? 5? ??? ????", position=1, classroom_id=classroom.id),
            Rule(content="?? ?? ?? ???", position=2, classroom_id=classroom.id),
            Rule(content="?? ???? ?? ????", position=3, classroom_id=classroom.id),
            Rule(content="?? ?? ??? ? 1? ?? ??????", position=4, classroom_id=classroom.id),
        ]
    )
    for key, value in default_settings().items():
        db.add(Setting(key=key, value=value))
    db.commit()


def default_settings():
    return {
        "school_name": "?? ?? ?",
        "class_name": "3?? 1?",
        "office_code": "",
        "office_name": "",
        "school_code": "",
        "school_display_name": "",
        "schedule_source": "pdf",
    }


def load_settings(db: Session):
    rows = db.scalars(select(Setting)).all()
    settings = default_settings()
    for row in rows:
        settings[row.key] = row.value
    return settings


def save_setting(db: Session, key: str, value: str):
    setting = db.get(Setting, key)
    if setting:
        setting.value = value
    else:
        db.add(Setting(key=key, value=value))


def normalize_schedule_source(value: str):
    allowed_values = {option[0] for option in SCHEDULE_SOURCE_OPTIONS}
    return value if value in allowed_values else "pdf"


def parse_year(raw_value: str):
    digits = re.sub(r"\D", "", raw_value or "")
    if len(digits) >= 4:
        return int(digits[:4])
    return None


def current_academic_year(reference_date: date | None = None):
    reference = reference_date or date.today()
    return reference.year if reference.month >= 3 else reference.year - 1


def academic_year_start(year: int):
    return date(year, 3, 1)


def academic_year_end(year: int):
    last_day = calendar.monthrange(year + 1, 2)[1]
    return date(year + 1, 2, last_day)


def build_import_message(source_label: str, summary: dict, academic_year: int | None = None):
    parts = [f"{source_label}에서 {summary['added']}개 일정을 불러왔습니다."]
    if summary["deleted"]:
        parts.append(f"기존 일정 {summary['deleted']}개를 같은 기간에서 교체했습니다.")
    if summary["skipped"]:
        parts.append(f"중복된 {summary['skipped']}개 일정은 건너뛰었습니다.")
    if academic_year:
        parts.append(f"{academic_year}학년도 기준으로 정리했습니다.")
    return " ".join(parts)


def import_schedule_events(db: Session, imported_events: list[dict], created_by: int, classroom_id: int, replace_existing: bool):
    if not imported_events:
        raise ValueError("불러올 일정이 없습니다.")

    normalized = []
    seen_keys = set()
    for item in sorted(imported_events, key=lambda row: (row["event_date"], row["title"])):
        key = (item["title"], item["event_date"])
        if key in seen_keys:
            continue
        seen_keys.add(key)
        normalized.append(item)

    start_date = normalized[0]["event_date"]
    end_date = normalized[-1]["event_date"]
    deleted_count = 0
    skipped_count = 0

    if replace_existing:
        existing_events = list(
            db.scalars(
                select(Event).where(
                    Event.classroom_id == classroom_id,
                    Event.event_date >= start_date,
                    Event.event_date <= end_date,
                )
            )
        )
        deleted_count = len(existing_events)
        for event in existing_events:
            db.delete(event)
        existing_keys = set()
    else:
        existing_keys = set(
            db.execute(
                select(Event.title, Event.event_date).where(
                    Event.classroom_id == classroom_id,
                    Event.event_date >= start_date,
                    Event.event_date <= end_date,
                )
            ).all()
        )

    added_count = 0
    for item in normalized:
        key = (item["title"], item["event_date"])
        if key in existing_keys:
            skipped_count += 1
            continue

        db.add(
            Event(
                title=item["title"],
                description=item.get("description", ""),
                event_date=item["event_date"],
                created_by=created_by,
                classroom_id=classroom_id,
                created_at=now(),
            )
        )
        existing_keys.add(key)
        added_count += 1

    db.commit()
    return {
        "added": added_count,
        "deleted": deleted_count,
        "skipped": skipped_count,
        "focus_month": start_date.replace(day=1),
    }


def load_neis_schedule(office_code: str, school_code: str, start_date: date, end_date: date, api_key: str):
    if not office_code or not school_code:
        raise ValueError("??? ????? ???? ??? ?? ??? ???.")

    rows = fetch_neis_rows(
        "SchoolSchedule",
        {
            "KEY": api_key,
            "ATPT_OFCDC_SC_CODE": office_code,
            "SD_SCHUL_CODE": school_code,
            "AA_FROM_YMD": start_date.strftime("%Y%m%d"),
            "AA_TO_YMD": end_date.strftime("%Y%m%d"),
            "pIndex": 1,
            "pSize": 1000,
        },
    )

    imported_events = []
    for row in rows:
        raw_date = (row.get("AA_YMD") or "").strip()
        title = clean_inline_text(row.get("EVENT_NM", ""))
        if not raw_date or not title:
            continue

        event_date = datetime.strptime(raw_date, "%Y%m%d").date()
        description_lines = ["????: NEIS ???? API"]

        grade_labels = []
        for field_name, label in (
            ("ONE_GRADE_EVENT_YN", "1??"),
            ("TW_GRADE_EVENT_YN", "2??"),
            ("THREE_GRADE_EVENT_YN", "3??"),
            ("FR_GRADE_EVENT_YN", "1??"),
            ("SCND_GRADE_EVENT_YN", "2??"),
            ("THRD_GRADE_EVENT_YN", "3??"),
        ):
            if row.get(field_name) == "Y" and label not in grade_labels:
                grade_labels.append(label)

        if grade_labels:
            description_lines.append(f"??: {', '.join(grade_labels)}")
        if row.get("EVENT_CNTNT"):
            description_lines.append(clean_inline_text(row["EVENT_CNTNT"]))
        if row.get("SBTR_DD_SC_NM"):
            description_lines.append(f"???? ??: {clean_inline_text(row['SBTR_DD_SC_NM'])}")

        imported_events.append(
            {
                "title": title,
                "description": "\n".join(description_lines),
                "event_date": event_date,
            }
        )

    if not imported_events:
        if api_key == "sample":
            raise ValueError("NEIS sample key?? ????? ?? ?? ? ????. ?? API ?? ?? ??? ???.")
        raise ValueError("NEIS ???? ??? ????. ???? ?? ??? ?? ??? ???.")

    return imported_events


def fetch_neis_rows(service_name: str, params: dict):
    query_params = urllib.parse.urlencode({"Type": "json", **params})
    url = f"https://open.neis.go.kr/hub/{service_name}?{query_params}"

    try:
        with urllib.request.urlopen(url, timeout=8) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, ValueError) as error:
        raise ValueError("NEIS ??? ???? ?????. ?? ? ?? ??? ???.") from error

    result = payload.get("RESULT")
    if result and result.get("CODE") not in {"INFO-000", "INFO-200"}:
        raise ValueError(result.get("MESSAGE", "NEIS ?? ?? ? ??? ??????."))

    service_rows = payload.get(service_name, [])
    if not isinstance(service_rows, list):
        return []

    for item in service_rows:
        if isinstance(item, dict) and "row" in item:
            return item.get("row", [])
        if isinstance(item, dict) and "head" in item:
            for head_item in item.get("head", []):
                if not isinstance(head_item, dict):
                    continue
                head_result = head_item.get("RESULT")
                if head_result and head_result.get("CODE") not in {"INFO-000", "INFO-200"}:
                    raise ValueError(head_result.get("MESSAGE", "NEIS ?? ?? ? ??? ??????."))

    return []


def parse_schedule_pdf(file_storage, academic_year: int | None = None):
    if PdfReader is None:
        raise ValueError("PDF ????? ??? pypdf ???? ?????.")

    try:
        file_storage.stream.seek(0)
        reader = PdfReader(file_storage.stream)
    except Exception as error:
        raise ValueError("PDF ??? ?? ?????. ??? ???? ??? ???.") from error

    page_texts = []
    for page in reader.pages:
        text = page.extract_text(extraction_mode="layout") or page.extract_text() or ""
        if text.strip():
            page_texts.append(text)

    full_text = "\n".join(page_texts).strip()
    if not full_text:
        raise ValueError("PDF?? ?? ? ?? ???? ????.")

    academic_year_match = re.search(rf"(20\d{{2}}){ACADEMIC_YEAR_TEXT}", full_text)
    detected_year = parse_year(academic_year_match.group(1) if academic_year_match else "")
    active_year = academic_year or detected_year or current_academic_year()
    imported_events = parse_schedule_pdf_text(full_text, active_year)

    if not imported_events:
        raise ValueError("PDF?? ?? ??? ?? ?????. ???? PDF?? ??? ???.")
    return imported_events, active_year


def parse_schedule_pdf_text(text: str, academic_year: int):
    lines = text.splitlines()
    header_rows = []
    month_pattern = re.compile(rf"(?:20\d{{2}}\s*)?(1[0-2]|[1-9])\s*{re.escape(MONTH_CHAR)}")

    for index, line in enumerate(lines):
        if line.count(MONTH_CHAR) < 2:
            continue
        if not re.match(rf"^\s*(?:20\d{{2}}\s*)?(1[0-2]|[1-9])\s*{re.escape(MONTH_CHAR)}", line):
            continue

        matches = list(month_pattern.finditer(line))
        if len(matches) >= 2:
            split_at = matches[1].start()
            header_rows.append((index, int(matches[0].group(1)), int(matches[1].group(1)), split_at))

    if not header_rows:
        return []

    imported_events = []
    for position, (header_index, left_month, right_month, split_at) in enumerate(header_rows):
        next_index = header_rows[position + 1][0] if position + 1 < len(header_rows) else len(lines)
        left_lines = []
        right_lines = []

        for line in lines[header_index + 1 : next_index]:
            if not line.strip():
                continue
            left_text, right_text = split_pdf_columns(line, split_at)
            if left_text:
                left_lines.append(left_text)
            if right_text:
                right_lines.append(right_text)

        imported_events.extend(parse_pdf_month_column(left_lines, left_month, academic_year))
        imported_events.extend(parse_pdf_month_column(right_lines, right_month, academic_year))

    return imported_events


def parse_pdf_month_column(lines: list[str], month: int, academic_year: int):
    items = []
    current_item = ""

    for raw_line in lines:
        line = raw_line.replace(" ", " ").strip()
        if not line:
            continue

        bullet_parts = re.split(r"[∙・]", line)
        if len(bullet_parts) > 1:
            if current_item:
                items.append(current_item)
                current_item = ""

            for part in bullet_parts[1:]:
                cleaned = normalize_pdf_fragment(part)
                if not cleaned:
                    continue
                if current_item:
                    items.append(current_item)
                current_item = cleaned
            continue

        if current_item and re.search(r"\d{1,2}\.\d{1,2}\.", line):
            current_item = f"{current_item} {normalize_pdf_continuation(line)}"
            continue

        stripped_no_space = line.replace(" ", "")
        if re.fullmatch(r"(?:\([^()]+\))+", stripped_no_space):
            if current_item:
                items.append(current_item)
                current_item = ""
            items.extend(re.findall(r"\([^()]+\)", line))
            continue

        current_item = f"{current_item} {normalize_pdf_continuation(line)}".strip() if current_item else normalize_pdf_fragment(line)

    if current_item:
        items.append(current_item)

    imported_events = []
    for item in items:
        imported_events.extend(parse_pdf_schedule_item(item, month, academic_year))
    return imported_events


def parse_pdf_schedule_item(item_text: str, month: int, academic_year: int):
    text = normalize_pdf_fragment(item_text, keep_leading_dates=True)
    if not text:
        return []

    explicit_range = re.search(
        r"(\d{1,2})\.(\d{1,2})\.\([^)]*\)\s*[~?-]\s*(\d{1,2})\.(\d{1,2})\.\([^)]*\)",
        text,
    )
    if explicit_range:
        title = clean_inline_text(text[: explicit_range.start()]) or "?? ??"
        dates = list(
            iter_dates_between(
                school_date_for_month_day(academic_year, int(explicit_range.group(1)), int(explicit_range.group(2))),
                school_date_for_month_day(academic_year, int(explicit_range.group(3)), int(explicit_range.group(4))),
            )
        )
        return build_imported_events(title, text, dates, source_label="PDF ?? ??")

    if text.startswith("(") and text.endswith(")") and ":" in text:
        day_expression, title = text[1:-1].split(":", 1)
        dates = parse_day_expression(day_expression, month, academic_year)
        return build_imported_events(clean_inline_text(title), text, dates, source_label="PDF ?? ??")

    date_match = re.search(r"\(([^()]+)\)\s*$", text)
    if not date_match:
        return []

    title = clean_inline_text(text[: date_match.start()]) or "?? ??"
    dates = parse_day_expression(date_match.group(1), month, academic_year)
    return build_imported_events(title, text, dates, source_label="PDF ?? ??")


def build_imported_events(title: str, original_text: str, dates: list[date], source_label: str):
    description = f"????: {source_label}\n?? ??: {clean_inline_text(original_text)}"
    return [{"title": title, "description": description, "event_date": target_date} for target_date in dates]


def split_pdf_columns(line: str, split_at: int):
    left_text = line[:split_at].strip()
    right_text = line[split_at:].strip()

    left_text, right_text = rebalance_pdf_boundary(left_text, right_text, "(", ")")
    left_text, right_text = rebalance_pdf_boundary(left_text, right_text, "[", "]")
    return left_text, right_text


def rebalance_pdf_boundary(left_text: str, right_text: str, open_char: str, close_char: str):
    if left_text.count(open_char) <= left_text.count(close_char):
        return left_text, right_text

    close_index = right_text.find(close_char)
    if close_index == -1:
        return left_text, right_text

    moved = right_text[: close_index + 1]
    remainder = right_text[close_index + 1 :]
    return f"{left_text}{moved}".strip(), remainder.strip()


def normalize_pdf_fragment(value: str, keep_leading_dates: bool = False):
    text = clean_inline_text(value)
    if not text:
        return ""

    if not keep_leading_dates:
        text = re.sub(r"^(?:(?:?|?|?|?|?|?|?)\s+){2,}", "", text)
    text = re.sub(r"\)(\d{1,2})+$", ")", text)
    text = re.sub(r"\](\d{1,2})+$", "]", text)
    text = re.sub(r"(?:\s+[???????])+$", "", text)
    text = re.sub(r"(?:\s+\d{1,2})+$", "", text)
    return text.strip()


def normalize_pdf_continuation(value: str):
    text = normalize_pdf_fragment(value, keep_leading_dates=True)
    return re.sub(r"^(?:\d{1,2}\s+)+(?=\d{1,2}\.\d{1,2}\.)", "", text).strip()


def parse_day_expression(expression: str, month: int, academic_year: int):
    expr = clean_inline_text(expression)
    expr = expr.replace("~", "-").replace("?", "-")
    expr = re.sub(r",\s*\d{1,2}:\d{2}$", "", expr)

    date_matches = re.findall(r"(\d{1,2})\.(\d{1,2})", expr)
    if len(date_matches) >= 2 and "-" in expr:
        start_month, start_day = map(int, date_matches[0])
        end_month, end_day = map(int, date_matches[-1])
        start_date = school_date_for_month_day(academic_year, start_month, start_day)
        end_date = school_date_for_month_day(academic_year, end_month, end_day)
        return list(iter_dates_between(start_date, end_date))
    if len(date_matches) == 1:
        parsed_month, parsed_day = map(int, date_matches[0])
        return [school_date_for_month_day(academic_year, parsed_month, parsed_day)]

    dates = []
    for part in expr.split(","):
        token = clean_inline_text(part.split(":", 1)[0])
        if not token:
            continue
        range_match = re.fullmatch(r"(\d{1,2})\s*[-]\s*(\d{1,2})", token)
        if range_match:
            start_day = int(range_match.group(1))
            end_day = int(range_match.group(2))
            dates.extend(
                iter_dates_between(
                    school_date_for_month_day(academic_year, month, start_day),
                    school_date_for_month_day(academic_year, month, end_day),
                )
            )
            continue
        if re.fullmatch(r"\d{1,2}", token):
            dates.append(school_date_for_month_day(academic_year, month, int(token)))

    unique_dates = []
    seen_dates = set()
    for target_date in sorted(dates):
        if target_date in seen_dates:
            continue
        seen_dates.add(target_date)
        unique_dates.append(target_date)
    return unique_dates


def school_date_for_month_day(academic_year: int, month: int, day: int):
    year = academic_year + 1 if month <= 2 else academic_year
    return date(year, month, day)


def iter_dates_between(start_date: date, end_date: date):
    if end_date < start_date:
        end_date = start_date

    current = start_date
    while current <= end_date:
        yield current
        current += timedelta(days=1)


def clean_inline_text(value: str):
    return re.sub(r"\s+", " ", (value or "").replace(" ", " ")).strip()


def search_schools(office_code: str, school_name: str, api_key: str):
    query_params = urllib.parse.urlencode(
        {
            "KEY": api_key,
            "Type": "json",
            "pIndex": 1,
            "pSize": 100,
            "ATPT_OFCDC_SC_CODE": office_code,
            "SCHUL_NM": school_name,
        }
    )
    url = f"https://open.neis.go.kr/hub/schoolInfo?{query_params}"

    try:
        with urllib.request.urlopen(url, timeout=5) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, ValueError):
        return []

    rows = payload.get("schoolInfo", [])
    schools = rows[1].get("row", []) if len(rows) > 1 else []
    return [
        {
            "office_code": row.get("ATPT_OFCDC_SC_CODE", office_code),
            "office_name": row.get("ATPT_OFCDC_SC_NM", ""),
            "school_code": row.get("SD_SCHUL_CODE", ""),
            "school_name": row.get("SCHUL_NM", ""),
            "school_type": row.get("SCHUL_KND_SC_NM", ""),
            "address": row.get("ORG_RDNMA", ""),
        }
        for row in schools[:20]
    ]


def add_creator_names(items):
    for item in items:
        item.creator_name = item.creator.name if getattr(item, "creator", None) else "? ? ??"


def add_student_info(items):
    for item in items:
        student = item.student
        item.student_name = student.name if student else "? ? ??"
        item.student_username = student.username if student else "-"


def get_meal_for_date(db: Session, target_date: date, force_refresh=False):
    cached = db.get(MealCache, target_date)
    if cached and not force_refresh:
        return decode_meal_cache(cached.content)

    settings = load_settings(db)
    office_code = settings.get("office_code", "").strip()
    school_code = settings.get("school_code", "").strip()
    api_key = get_neis_api_key()
    if not office_code or not school_code:
        return [
            {
                "name": "??",
                "dishes": [],
                "calories": "",
                "nutrition_lines": ["??? ???? ??? ??? ?? ??? ???? ??? ???? ?????."],
            }
        ]

    query_params = urllib.parse.urlencode(
        {
            "KEY": api_key,
            "Type": "json",
            "ATPT_OFCDC_SC_CODE": office_code,
            "SD_SCHUL_CODE": school_code,
            "MLSV_YMD": target_date.strftime("%Y%m%d"),
        }
    )
    url = f"https://open.neis.go.kr/hub/mealServiceDietInfo?{query_params}"
    try:
        with urllib.request.urlopen(url, timeout=5) as response:
            payload = json.loads(response.read().decode("utf-8"))
        rows = payload.get("mealServiceDietInfo", [])
        meal_rows = rows[1].get("row", []) if len(rows) > 1 else []
        sections = build_meal_sections(meal_rows)
    except (urllib.error.URLError, TimeoutError, ValueError, KeyError, IndexError, TypeError):
        if cached:
            return decode_meal_cache(cached.content)
        return [
            {
                "name": "??",
                "dishes": [],
                "calories": "",
                "nutrition_lines": ["?? ??? ???? ?????. ?? ? ?? ??? ???."],
            }
        ]

    if cached:
        cached.content = encode_meal_cache(sections)
        cached.fetched_at = now()
    else:
        db.add(MealCache(meal_date=target_date, content=encode_meal_cache(sections), fetched_at=now()))
    db.commit()
    return sections


def build_meal_sections(meal_rows):
    if not meal_rows:
        return [
            {
                "name": "??",
                "dishes": [],
                "calories": "",
                "nutrition_lines": ["??? ?? ??? ????."],
            }
        ]

    ordered_rows = sorted(meal_rows, key=meal_row_sort_key)
    sections = []

    for row in ordered_rows:
        meal_name = clean_inline_text(row.get("MMEAL_SC_NM", "")) or "??"
        dishes = [clean_inline_text(part) for part in re.split(r"<br\s*/?>", row.get("DDISH_NM", "") or "") if clean_inline_text(part)]
        calories = clean_inline_text(row.get("CAL_INFO", ""))
        nutrition_lines = [
            clean_inline_text(part)
            for part in re.split(r"<br\s*/?>", row.get("NTR_INFO", "") or "")
            if clean_inline_text(part)
        ]

        sections.append(
            {
                "name": meal_name,
                "dishes": dishes,
                "calories": calories,
                "nutrition_lines": nutrition_lines,
            }
        )

    return sections


def encode_meal_cache(sections):
    return json.dumps({"version": 2, "sections": sections}, ensure_ascii=False)


def decode_meal_cache(content: str):
    try:
        payload = json.loads(content)
    except (TypeError, ValueError):
        return [
            {
                "name": "??",
                "dishes": [clean_inline_text(line) for line in (content or "").splitlines() if clean_inline_text(line)],
                "calories": "",
                "nutrition_lines": [],
            }
        ]

    if isinstance(payload, dict) and payload.get("version") == 2:
        return payload.get("sections", [])

    return [
        {
            "name": "??",
            "dishes": [clean_inline_text(line) for line in (content or "").splitlines() if clean_inline_text(line)],
            "calories": "",
            "nutrition_lines": [],
        }
    ]


def meal_row_sort_key(row):
    meal_code = clean_inline_text(row.get("MMEAL_SC_CODE", ""))
    meal_name = clean_inline_text(row.get("MMEAL_SC_NM", ""))
    ordering = {
        "1": 0,
        "??": 0,
        "??": 0,
        "2": 1,
        "??": 1,
        "??": 1,
        "3": 2,
        "??": 2,
        "??": 2,
    }
    return ordering.get(meal_code, ordering.get(meal_name, 99)), meal_name


def pick_representative_meal_section(sections, preferred_names=("중식",)):
    normalized_sections = sections or []
    for preferred_name in preferred_names:
        for section in normalized_sections:
            if clean_inline_text(section.get("name", "")) == preferred_name:
                return section
    return normalized_sections[0] if normalized_sections else {"name": "급식 없음", "dishes": [], "calories": "", "nutrition_lines": []}


def build_month_grid(month_date: date, events):
    cal = calendar.Calendar(firstweekday=6)
    events_by_day = {}
    for event in events:
        key = event.event_date.isoformat()
        events_by_day.setdefault(key, []).append(event)

    rows = []
    for week in cal.monthdatescalendar(month_date.year, month_date.month):
        rows.append(
            [
                {
                    "date": day,
                    "in_month": day.month == month_date.month,
                    "events": events_by_day.get(day.isoformat(), []),
                    "is_today": day == date.today(),
                    "is_upcoming": date.today() <= day <= date.today() + timedelta(days=14),
                }
                for day in week
            ]
        )
    return rows


def build_dashboard_calendar_items(events, assignments, employment_posts):
    items = []

    for event in events:
        items.append(
            {
                "date": event.event_date,
                "title": event.title,
                "description": event.description or "세부 설명 없음",
                "category": "academic",
                "category_label": "학사 일정",
                "meta": event.event_date.strftime("%Y.%m.%d"),
                "url": url_for("schedule", month=event.event_date.strftime("%Y-%m")),
            }
        )

    for assignment in assignments:
        if assignment.due_at is None:
            continue
        items.append(
            {
                "date": assignment.due_at.date(),
                "title": assignment.title,
                "description": assignment.description or "과제 설명 없음",
                "category": "assignment",
                "category_label": "과제",
                "meta": assignment.due_at.strftime("%Y.%m.%d %H:%M"),
                "url": url_for("assignments"),
            }
        )

    for post in employment_posts:
        items.append(
            {
                "date": post.created_at.date(),
                "title": post.title,
                "description": f"{post.company}\n{post.content}",
                "category": "employment",
                "category_label": "취업 정보",
                "meta": post.created_at.strftime("%Y.%m.%d"),
                "url": url_for("employment"),
            }
        )

    items.sort(key=lambda item: (item["date"], dashboard_category_order(item["category"]), item["title"]))
    return items


def build_dashboard_calendar(month_date: date, items):
    cal = calendar.Calendar(firstweekday=6)
    items_by_day = {}
    for item in items:
        items_by_day.setdefault(item["date"].isoformat(), []).append(item)

    rows = []
    for week in cal.monthdatescalendar(month_date.year, month_date.month):
        week_cells = []
        for day in week:
            day_items = items_by_day.get(day.isoformat(), [])
            week_cells.append(
                {
                    "date": day,
                    "in_month": day.month == month_date.month,
                    "is_today": day == date.today(),
                    "items": day_items,
                    "visible_items": day_items[:2],
                    "remaining_count": max(0, len(day_items) - 2),
                }
            )
        rows.append(week_cells)
    return rows, items_by_day


def dashboard_category_order(category: str):
    return {"academic": 0, "assignment": 1, "employment": 2}.get(category, 99)


def parse_focus_date(value: str | None, month_date: date):
    if not value:
        return None
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        return None
    if parsed.year != month_date.year or parsed.month != month_date.month:
        return None
    return parsed


def parse_month(month_str):
    try:
        return datetime.strptime(f"{month_str}-01", "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return date.today().replace(day=1)


def week_start_for(target_date: date):
    return target_date - timedelta(days=target_date.weekday())


def now():
    return datetime.now().replace(microsecond=0)


def get_allowed_email_domains():
    raw_domains = os.getenv("ALLOWED_EMAIL_DOMAINS", DEFAULT_ALLOWED_EMAIL_DOMAINS)
    return [domain.strip().lower() for domain in raw_domains.split(",") if domain.strip()]


def is_allowed_school_email(email: str):
    email = (email or "").strip().lower()
    if "@" not in email:
        return False
    return email.split("@", 1)[1] in get_allowed_email_domains()


def build_unique_username(db: Session, email: str):
    local_part = re.sub(r"[^a-z0-9]+", "", email.split("@", 1)[0].lower()) or "user"
    candidate = local_part[:30]
    suffix = 1
    while db.scalar(select(User).where(User.username == candidate)):
        suffix += 1
        candidate = f"{local_part[:24]}{suffix}"
    return candidate


def build_classroom_slug(academic_year: int, grade: int, class_number: int):
    return f"{academic_year % 100:02d}g{grade}c{class_number}"


def add_membership_user_info(items):
    for item in items:
        user = item.user
        item.user_name = user.name if user else "-"
        item.user_email = user.email if user else "-"
        item.user_type = user.user_type if user else "student"


def add_membership_classroom_info(items):
    for item in items:
        classroom = item.classroom
        item.classroom_title = classroom.title if classroom else "-"
        item.classroom_slug = classroom.slug if classroom else "-"


def get_classroom_membership(db: Session, user_id: int, classroom_id: int):
    return db.scalar(
        select(ClassroomMembership).where(
            ClassroomMembership.user_id == user_id,
            ClassroomMembership.classroom_id == classroom_id,
            ClassroomMembership.status == "approved",
        )
    )


def can_access_classroom(user: User | None, classroom: Classroom | None, membership: ClassroomMembership | None = None):
    if user is None or classroom is None:
        return False
    if user.role in {"admin", "teacher"}:
        return True
    return membership is not None and membership.status == "approved"


def can_manage_classroom_members(user: User | None, classroom: Classroom | None):
    return bool(user and classroom and user.role in {"admin", "teacher"})


def can_manage_classroom_archive(user: User | None, classroom: Classroom | None, membership: ClassroomMembership | None = None):
    return can_access_classroom(user, classroom, membership)


def can_delete_classroom(user: User | None, classroom: Classroom | None):
    return bool(user and classroom and classroom.homeroom_teacher_id == user.id)


def get_accessible_classrooms(db: Session, user: User | None, archived: bool = False):
    if user is None:
        return []
    archive_filter = Classroom.archived_at.is_not(None) if archived else Classroom.archived_at.is_(None)
    if user.role in {"admin", "teacher"}:
        return list(
            db.scalars(
                select(Classroom)
                .where(archive_filter)
                .order_by(Classroom.academic_year.desc(), Classroom.grade.desc(), Classroom.class_number.asc(), Classroom.created_at.desc())
            )
        )

    return list(
        db.scalars(
            select(Classroom)
            .join(ClassroomMembership, ClassroomMembership.classroom_id == Classroom.id)
            .where(
                ClassroomMembership.user_id == user.id,
                ClassroomMembership.status == "approved",
                archive_filter,
            )
            .order_by(Classroom.academic_year.desc(), Classroom.grade.desc(), Classroom.class_number.asc(), Classroom.created_at.desc())
        )
    )


def select_default_classroom(db: Session, user: User | None, include_archived: bool = False):
    if user is None:
        return None, None
    if user.role in {"admin", "teacher"}:
        stmt = select(Classroom)
        if not include_archived:
            stmt = stmt.where(Classroom.archived_at.is_(None))
        classroom = db.scalar(
            stmt.order_by(Classroom.academic_year.desc(), Classroom.grade.desc(), Classroom.class_number.asc(), Classroom.created_at.desc())
        )
        if classroom is None:
            return None, None
        return classroom, get_classroom_membership(db, user.id, classroom.id)

    stmt = select(ClassroomMembership).where(ClassroomMembership.user_id == user.id, ClassroomMembership.status == "approved")
    if not include_archived:
        stmt = stmt.join(Classroom, Classroom.id == ClassroomMembership.classroom_id).where(Classroom.archived_at.is_(None))
    membership = db.scalar(
        stmt.order_by(
            ClassroomMembership.role == "teacher",
            ClassroomMembership.approved_at.desc().nullslast(),
            ClassroomMembership.created_at.desc(),
        )
    )
    if membership is None:
        return None, None
    return membership.classroom, membership


def get_neis_api_key():
    return os.getenv("NEIS_API_KEY", "").strip() or "sample"


def login_required(view):
    @wraps(view)
    def wrapped_view(*args, **kwargs):
        if g.user is None:
            return redirect(url_for("login"))
        return view(*args, **kwargs)

    return wrapped_view


def classroom_required(view):
    @wraps(view)
    def wrapped_view(*args, **kwargs):
        if g.user is None:
            return redirect(url_for("login"))
        if g.classroom is None or not can_access_classroom(g.user, g.classroom, g.membership):
            flash("?? ?? ??? ??? ??? ???.", "error")
            return redirect(url_for("classes"))
        return view(*args, **kwargs)

    return wrapped_view


def has_role(*roles):
    return bool(g.user and g.user.role in roles)


def require_roles(*roles):
    if not has_role(*roles):
        abort(403)


def roles_required(*roles):
    def decorator(view):
        @wraps(view)
        def wrapped_view(*args, **kwargs):
            if g.user is None:
                return redirect(url_for("login"))
            require_roles(*roles)
            return view(*args, **kwargs)

        return wrapped_view

    return decorator
