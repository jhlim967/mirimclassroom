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
from sqlalchemy import Date, DateTime, ForeignKey, Integer, String, Text, create_engine, func, select
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, relationship, sessionmaker
from werkzeug.security import check_password_hash, generate_password_hash

try:
    from pypdf import PdfReader
except ImportError:  # pragma: no cover - handled at runtime if dependency is missing
    PdfReader = None


BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_SQLITE_PATH = Path(os.getenv("LOCALAPPDATA", str(BASE_DIR))) / "class_home_app" / "class_home.db"
ROLE_LABELS = {
    "admin": "관리자",
    "teacher": "교사",
    "career": "취업 담당",
    "student": "학생",
}
OFFICE_OPTIONS = [
    {"code": "B10", "name": "서울특별시교육청"},
    {"code": "C10", "name": "부산광역시교육청"},
    {"code": "D10", "name": "대구광역시교육청"},
    {"code": "E10", "name": "인천광역시교육청"},
    {"code": "F10", "name": "광주광역시교육청"},
    {"code": "G10", "name": "대전광역시교육청"},
    {"code": "H10", "name": "울산광역시교육청"},
    {"code": "I10", "name": "세종특별자치시교육청"},
    {"code": "J10", "name": "경기도교육청"},
    {"code": "K10", "name": "강원특별자치도교육청"},
    {"code": "M10", "name": "충청북도교육청"},
    {"code": "N10", "name": "충청남도교육청"},
    {"code": "P10", "name": "전북특별자치도교육청"},
    {"code": "Q10", "name": "전라남도교육청"},
    {"code": "R10", "name": "경상북도교육청"},
    {"code": "S10", "name": "경상남도교육청"},
    {"code": "T10", "name": "제주특별자치도교육청"},
]
SCHEDULE_SOURCE_OPTIONS = [
    ("pdf", "PDF 자동 추출"),
    ("neis", "NEIS 학사일정 API"),
]


class Base(DeclarativeBase):
    def __getitem__(self, key):
        return getattr(self, key)


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(50), unique=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


class Event(Base):
    __tablename__ = "events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    event_date: Mapped[date] = mapped_column(Date, nullable=False)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    creator: Mapped[User] = relationship()


class EmploymentPost(Base):
    __tablename__ = "employment_posts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    company: Mapped[str] = mapped_column(String(200), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    url: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    creator: Mapped[User] = relationship()


class Portfolio(Base):
    __tablename__ = "portfolios"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    summary: Mapped[str] = mapped_column(Text, default="", nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    link: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    student: Mapped[User] = relationship()


class Rule(Base):
    __tablename__ = "rules"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class Penalty(Base):
    __tablename__ = "penalties"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    student_name: Mapped[str] = mapped_column(String(100), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    week_start: Mapped[date] = mapped_column(Date, nullable=False)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    creator: Mapped[User] = relationship()


class Announcement(Base):
    __tablename__ = "announcements"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    creator: Mapped[User] = relationship()


class Assignment(Base):
    __tablename__ = "assignments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    due_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    creator: Mapped[User] = relationship()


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

    engine = create_engine(app.config["DATABASE_URL"], future=True)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False, future=True)
    app.config["ENGINE"] = engine
    app.config["SESSION_LOCAL"] = SessionLocal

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
            "settings": settings,
        }

    @app.before_request
    def open_session():
        g.db = SessionLocal()
        user_id = session.get("user_id")
        g.user = g.db.get(User, user_id) if user_id else None

    @app.teardown_request
    def close_session(_error=None):
        db = g.pop("db", None)
        if db is not None:
            db.close()

    with app.app_context():
        ensure_database(engine, SessionLocal)

    @app.route("/")
    def index():
        return redirect(url_for("dashboard" if g.user else "login"))

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if g.user:
            return redirect(url_for("dashboard"))
        if request.method == "POST":
            username = request.form["username"].strip()
            password = request.form["password"].strip()
            user = g.db.scalar(select(User).where(User.username == username))
            if not user or not check_password_hash(user.password_hash, password):
                flash("아이디 또는 비밀번호가 맞지 않습니다.", "error")
            else:
                session.clear()
                session["user_id"] = user.id
                flash(f"{user.name}님, 반갑습니다.", "success")
                return redirect(url_for("dashboard"))
        return render_template("login.html")

    @app.route("/logout")
    def logout():
        session.clear()
        flash("로그아웃되었습니다.", "success")
        return redirect(url_for("login"))

    @app.route("/dashboard")
    @login_required
    def dashboard():
        upcoming_events = list(
            g.db.scalars(
                select(Event).where(Event.event_date >= date.today()).order_by(Event.event_date.asc()).limit(5)
            )
        )
        add_creator_names(upcoming_events)
        urgent_events = [event for event in upcoming_events if (event.event_date - date.today()).days <= 14]

        recent_posts = list(g.db.scalars(select(EmploymentPost).order_by(EmploymentPost.created_at.desc()).limit(3)))
        add_creator_names(recent_posts)

        announcements = list(g.db.scalars(select(Announcement).order_by(Announcement.created_at.desc()).limit(5)))
        add_creator_names(announcements)

        assignments = list(
            g.db.scalars(select(Assignment).order_by(Assignment.due_at.asc().nullslast(), Assignment.created_at.desc()).limit(4))
        )
        add_creator_names(assignments)

        current_week = week_start_for(date.today())
        penalties = list(
            g.db.scalars(
                select(Penalty).where(Penalty.week_start == current_week).order_by(Penalty.created_at.desc())
            )
        )
        add_creator_names(penalties)

        portfolio_count = g.db.scalar(select(func.count()).select_from(Portfolio)) or 0
        student_portfolio_count = (
            g.db.scalar(select(func.count()).select_from(Portfolio).where(Portfolio.student_id == g.user.id)) or 0
        )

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
            can_view_all=has_role("admin", "teacher"),
            can_manage_announcements=has_role("admin", "teacher"),
        )

    @app.route("/announcements", methods=["POST"])
    @login_required
    @roles_required("admin", "teacher")
    def create_announcement():
        title = request.form["title"].strip()
        content = request.form["content"].strip()
        if not title or not content:
            flash("공지 제목과 내용을 입력해 주세요.", "error")
        else:
            g.db.add(Announcement(title=title, content=content, created_by=g.user.id, created_at=now()))
            g.db.commit()
            flash("공지사항이 등록되었습니다.", "success")
        return redirect(url_for("dashboard"))

    @app.route("/announcements/<int:announcement_id>/delete", methods=["POST"])
    @login_required
    @roles_required("admin", "teacher")
    def delete_announcement(announcement_id):
        announcement = g.db.get(Announcement, announcement_id)
        if announcement:
            g.db.delete(announcement)
            g.db.commit()
        flash("공지사항을 삭제했습니다.", "success")
        return redirect(url_for("dashboard"))

    @app.route("/schedule", methods=["GET", "POST"])
    @login_required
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
                                replace_existing=replace_existing,
                            )
                            flash(build_import_message("NEIS", summary), "success")
                            return redirect(url_for("schedule", month=summary["focus_month"].strftime("%Y-%m")))

        month_start = month_date.replace(day=1)
        month_end = date(month_date.year, month_date.month, calendar.monthrange(month_date.year, month_date.month)[1])
        month_events = list(
            g.db.scalars(
                select(Event)
                .where(Event.event_date >= month_start, Event.event_date <= month_end)
                .order_by(Event.event_date.asc())
            )
        )
        add_creator_names(month_events)
        upcoming = list(
            g.db.scalars(select(Event).where(Event.event_date >= date.today()).order_by(Event.event_date.asc()).limit(8))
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
    @roles_required("admin", "teacher")
    def edit_event(event_id):
        event = g.db.get(Event, event_id)
        if event is None:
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
    @roles_required("admin", "teacher")
    def delete_event(event_id):
        event = g.db.get(Event, event_id)
        if event:
            redirect_month = event.event_date.strftime("%Y-%m")
            g.db.delete(event)
            g.db.commit()
            flash("일정을 삭제했습니다.", "success")
            return redirect(url_for("schedule", month=redirect_month))
        flash("삭제할 일정이 없습니다.", "error")
        return redirect(url_for("schedule"))

    @app.route("/employment", methods=["GET", "POST"])
    @login_required
    def employment():
        if request.method == "POST":
            require_roles("admin", "career")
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
                        created_at=now(),
                    )
                )
                g.db.commit()
                flash("취업 정보가 등록되었습니다.", "success")
                return redirect(url_for("employment"))

        posts = list(g.db.scalars(select(EmploymentPost).order_by(EmploymentPost.created_at.desc())))
        add_creator_names(posts)
        return render_template("employment.html", posts=posts, can_manage_employment=has_role("admin", "career"))

    @app.route("/employment/<int:post_id>/delete", methods=["POST"])
    @login_required
    @roles_required("admin", "career")
    def delete_employment(post_id):
        post = g.db.get(EmploymentPost, post_id)
        if post:
            g.db.delete(post)
            g.db.commit()
        flash("취업 정보를 삭제했습니다.", "success")
        return redirect(url_for("employment"))

    @app.route("/meals")
    @login_required
    def meals():
        offset = int(request.args.get("offset", "0"))
        week_start = week_start_for(date.today()) + timedelta(days=offset * 7)
        force_refresh = request.args.get("refresh") == "1" and has_role("admin", "teacher")
        meal_entries = []
        for day_index in range(5):
            meal_date = week_start + timedelta(days=day_index)
            meal_entries.append({"date": meal_date, "content": get_meal_for_date(g.db, meal_date, force_refresh)})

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
                        created_at=now(),
                    )
                )
                g.db.commit()
                flash("과제가 등록되었습니다.", "success")
                return redirect(url_for("assignments"))

        assignment_rows = list(g.db.scalars(select(Assignment).order_by(Assignment.due_at.asc().nullslast(), Assignment.created_at.desc())))
        add_creator_names(assignment_rows)
        return render_template(
            "assignments.html",
            assignments=assignment_rows,
            can_manage_assignments=has_role("admin", "teacher"),
        )

    @app.route("/assignments/<int:assignment_id>/delete", methods=["POST"])
    @login_required
    @roles_required("admin", "teacher")
    def delete_assignment(assignment_id):
        assignment = g.db.get(Assignment, assignment_id)
        if assignment:
            g.db.delete(assignment)
            g.db.commit()
        flash("과제를 삭제했습니다.", "success")
        return redirect(url_for("assignments"))

    @app.route("/portfolios", methods=["GET", "POST"])
    @login_required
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
                        updated_at=now(),
                    )
                )
                g.db.commit()
                flash("포트폴리오가 등록되었습니다.", "success")
                return redirect(url_for("portfolios"))

        stmt = select(Portfolio).order_by(Portfolio.updated_at.desc())
        if not has_role("admin", "teacher"):
            stmt = stmt.where(Portfolio.student_id == g.user.id)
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
    def delete_portfolio(portfolio_id):
        portfolio = g.db.get(Portfolio, portfolio_id)
        if not portfolio:
            abort(404)
        if not (has_role("admin") or portfolio.student_id == g.user.id):
            abort(403)
        g.db.delete(portfolio)
        g.db.commit()
        flash("포트폴리오를 삭제했습니다.", "success")
        return redirect(url_for("portfolios"))

    @app.route("/rules", methods=["GET", "POST"])
    @login_required
    def rules():
        if request.method == "POST":
            require_roles("admin", "teacher")
            content = request.form["content"].strip()
            if not content:
                flash("규칙 내용을 입력해 주세요.", "error")
            else:
                next_position = (g.db.scalar(select(func.max(Rule.position))) or 0) + 1
                g.db.add(Rule(content=content, position=next_position))
                g.db.commit()
                flash("학급 규칙이 추가되었습니다.", "success")
                return redirect(url_for("rules"))

        rules_rows = list(g.db.scalars(select(Rule).order_by(Rule.position.asc(), Rule.id.asc())))
        return render_template("rules.html", rules=rules_rows, can_manage_rules=has_role("admin", "teacher"))

    @app.route("/rules/<int:rule_id>/delete", methods=["POST"])
    @login_required
    @roles_required("admin", "teacher")
    def delete_rule(rule_id):
        rule = g.db.get(Rule, rule_id)
        if rule:
            g.db.delete(rule)
            g.db.commit()
        flash("규칙을 삭제했습니다.", "success")
        return redirect(url_for("rules"))

    @app.route("/penalties", methods=["GET", "POST"])
    @login_required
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
                        created_at=now(),
                    )
                )
                g.db.commit()
                flash("패널티 내역이 등록되었습니다.", "success")
                return redirect(url_for("penalties", offset=week_offset))

        penalty_rows = list(
            g.db.scalars(
                select(Penalty).where(Penalty.week_start == current_week).order_by(Penalty.created_at.desc())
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
    @roles_required("admin", "teacher")
    def delete_penalty(penalty_id):
        penalty = g.db.get(Penalty, penalty_id)
        if penalty:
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


def ensure_database(engine, session_local):
    Base.metadata.create_all(engine)
    with session_local() as db:
        user_count = db.scalar(select(func.count()).select_from(User)) or 0
        if user_count == 0:
            seed_demo_data(db)


def seed_demo_data(db: Session):
    timestamp = now()
    monday = week_start_for(date.today())
    users = [
        User(username="admin", password_hash=generate_password_hash("admin1234"), name="관리자", role="admin", created_at=timestamp),
        User(username="teacher", password_hash=generate_password_hash("teacher1234"), name="담임교사", role="teacher", created_at=timestamp),
        User(username="career", password_hash=generate_password_hash("career1234"), name="취업담당", role="career", created_at=timestamp),
        User(username="student1", password_hash=generate_password_hash("student1234"), name="김학생", role="student", created_at=timestamp),
        User(username="student2", password_hash=generate_password_hash("student1234"), name="이학생", role="student", created_at=timestamp),
    ]
    db.add_all(users)
    db.flush()

    admin = next(user for user in users if user.username == "admin")
    career = next(user for user in users if user.username == "career")
    student = next(user for user in users if user.username == "student1")
    today = date.today()

    db.add_all(
        [
            Event(title="중간고사", description="이번 달 중간고사 일정입니다.", event_date=today + timedelta(days=3), created_by=admin.id, created_at=timestamp),
            Event(title="이력서 클리닉", description="취업 준비 학생 대상 컨설팅", event_date=today + timedelta(days=8), created_by=admin.id, created_at=timestamp),
            Event(title="현장체험학습", description="학급 외부 활동", event_date=today + timedelta(days=15), created_by=admin.id, created_at=timestamp),
            EmploymentPost(title="웹개발 인턴 모집", company="에이스테크", content="포트폴리오 제출 필수, HTML/CSS/JS 가능자 우대", url="https://example.com/jobs/web", created_by=career.id, created_at=timestamp),
            EmploymentPost(title="UI 디자이너 채용", company="드림스튜디오", content="Figma 경험자 우대, 4월 말 서류 마감", url="https://example.com/jobs/design", created_by=career.id, created_at=timestamp),
            Assignment(title="포트폴리오 1차 제출", description="메인 프로젝트 소개와 대표 작업 2개를 정리해서 올리기", due_at=timestamp + timedelta(days=5), created_by=admin.id, created_at=timestamp),
            Portfolio(student_id=student.id, title="프론트엔드 포트폴리오", summary="반응형 웹 프로젝트 3종 정리", content="HTML, CSS, JavaScript 기반의 반응형 웹 페이지와 팀 프로젝트 기여 내용을 정리했습니다.", link="https://portfolio.example.com/student1", updated_at=timestamp),
            Penalty(student_name="김학생", reason="지각 2회", week_start=monday, created_by=admin.id, created_at=timestamp),
            Penalty(student_name="이학생", reason="과제 미제출", week_start=monday, created_by=admin.id, created_at=timestamp),
            Announcement(title="이번 주 공지", content="포트폴리오 1차 점검이 금요일에 진행됩니다.", created_by=admin.id, created_at=timestamp),
            Announcement(title="취업 정보 안내", content="새로운 인턴 공고가 올라왔으니 확인해 주세요.", created_by=admin.id, created_at=timestamp),
        ]
    )
    db.add_all(
        [
            Rule(content="수업 시작 5분 전까지 착석하기", position=1),
            Rule(content="과제 제출 기한 지키기", position=2),
            Rule(content="서로 존중하는 언어 사용하기", position=3),
            Rule(content="취업 준비 자료는 주 1회 이상 업데이트하기", position=4),
        ]
    )
    for key, value in default_settings().items():
        db.add(Setting(key=key, value=value))
    db.commit()


def default_settings():
    return {
        "school_name": "학급 운영 홈",
        "class_name": "3학년 1반",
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


def import_schedule_events(db: Session, imported_events: list[dict], created_by: int, replace_existing: bool):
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
            db.scalars(select(Event).where(Event.event_date >= start_date, Event.event_date <= end_date))
        )
        deleted_count = len(existing_events)
        for event in existing_events:
            db.delete(event)
        existing_keys = set()
    else:
        existing_keys = set(
            db.execute(
                select(Event.title, Event.event_date).where(Event.event_date >= start_date, Event.event_date <= end_date)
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
        raise ValueError("관리자 페이지에서 교육청과 학교를 먼저 저장해 주세요.")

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
        description_lines = ["불러오기: NEIS 학사일정 API"]

        grade_labels = []
        for field_name, label in (
            ("ONE_GRADE_EVENT_YN", "1학년"),
            ("TW_GRADE_EVENT_YN", "2학년"),
            ("THREE_GRADE_EVENT_YN", "3학년"),
            ("FR_GRADE_EVENT_YN", "1학년"),
            ("SCND_GRADE_EVENT_YN", "2학년"),
            ("THRD_GRADE_EVENT_YN", "3학년"),
        ):
            if row.get(field_name) == "Y" and label not in grade_labels:
                grade_labels.append(label)

        if grade_labels:
            description_lines.append(f"대상: {', '.join(grade_labels)}")
        if row.get("EVENT_CNTNT"):
            description_lines.append(clean_inline_text(row["EVENT_CNTNT"]))
        if row.get("SBTR_DD_SC_NM"):
            description_lines.append(f"수업일수 구분: {clean_inline_text(row['SBTR_DD_SC_NM'])}")

        imported_events.append(
            {
                "title": title,
                "description": "\n".join(description_lines),
                "event_date": event_date,
            }
        )

    if not imported_events:
        if api_key == "sample":
            raise ValueError("NEIS sample key로는 학사일정이 비어 보일 수 있습니다. 실제 API 키로 다시 시도해 주세요.")
        raise ValueError("NEIS 학사일정 결과가 없습니다. 기간이나 학교 설정을 다시 확인해 주세요.")

    return imported_events


def fetch_neis_rows(service_name: str, params: dict):
    query_params = urllib.parse.urlencode({"Type": "json", **params})
    url = f"https://open.neis.go.kr/hub/{service_name}?{query_params}"

    try:
        with urllib.request.urlopen(url, timeout=8) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, ValueError) as error:
        raise ValueError("NEIS 정보를 불러오지 못했습니다. 잠시 후 다시 시도해 주세요.") from error

    result = payload.get("RESULT")
    if result and result.get("CODE") not in {"INFO-000", "INFO-200"}:
        raise ValueError(result.get("MESSAGE", "NEIS 응답 처리 중 오류가 발생했습니다."))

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
                    raise ValueError(head_result.get("MESSAGE", "NEIS 응답 처리 중 오류가 발생했습니다."))

    return []


def parse_schedule_pdf(file_storage, academic_year: int | None = None):
    if PdfReader is None:
        raise ValueError("PDF 불러오기를 쓰려면 pypdf 패키지가 필요합니다.")

    try:
        file_storage.stream.seek(0)
        reader = PdfReader(file_storage.stream)
    except Exception as error:  # pragma: no cover - depends on uploaded file
        raise ValueError("PDF 파일을 읽지 못했습니다. 다른 파일인지 확인해 주세요.") from error

    page_texts = []
    for page in reader.pages:
        text = page.extract_text(extraction_mode="layout") or page.extract_text() or ""
        if text.strip():
            page_texts.append(text)

    full_text = "\n".join(page_texts).strip()
    if not full_text:
        raise ValueError("PDF에서 읽을 수 있는 텍스트가 없습니다.")

    academic_year_match = re.search(r"(20\d{2})\ud559\ub144\ub3c4", full_text)
    detected_year = parse_year(academic_year_match.group(1) if academic_year_match else "")
    active_year = academic_year or detected_year or current_academic_year()
    imported_events = parse_schedule_pdf_text(full_text, active_year)

    if not imported_events:
        raise ValueError("PDF에서 학사 일정을 찾지 못했습니다. 표 형태의 학사일정 PDF인지 확인해 주세요.")
    return imported_events, active_year


def parse_schedule_pdf_text(text: str, academic_year: int):
    lines = text.splitlines()
    header_rows = []
    month_pattern = re.compile(r"(?:20\d{2}\s*)?(1[0-2]|[1-9])\s*\uc6d4")

    for index, line in enumerate(lines):
        if line.count("\uc6d4") < 2:
            continue
        if not re.match(r"^\s*(?:20\d{2}\s*)?(1[0-2]|[1-9])\s*\uc6d4", line):
            continue

        matches = list(month_pattern.finditer(line))
        if len(matches) >= 2:
            split_at = (matches[0].end() + matches[1].start()) // 2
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
            left_text = line[:split_at].strip()
            right_text = line[split_at:].strip()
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
        line = raw_line.replace("\u00a0", " ").strip()
        if not line:
            continue

        bullet_parts = re.split(r"[\u2219\u30fb]", line)
        if len(bullet_parts) > 1:
            if current_item:
                items.append(current_item)
                current_item = ""

            for part in bullet_parts[1:]:
                cleaned = clean_inline_text(part)
                if not cleaned:
                    continue
                if current_item:
                    items.append(current_item)
                current_item = cleaned
            continue

        if current_item and re.search(r"\d{1,2}\.\d{1,2}\.", line):
            current_item = f"{current_item} {clean_inline_text(line)}"
            continue

        stripped_no_space = line.replace(" ", "")
        if re.fullmatch(r"(?:\([^()]+\))+", stripped_no_space):
            if current_item:
                items.append(current_item)
                current_item = ""
            items.extend(re.findall(r"\([^()]+\)", line))
            continue

    if current_item:
        items.append(current_item)

    imported_events = []
    for item in items:
        imported_events.extend(parse_pdf_schedule_item(item, month, academic_year))
    return imported_events


def parse_pdf_schedule_item(item_text: str, month: int, academic_year: int):
    text = clean_inline_text(item_text)
    if not text:
        return []

    explicit_range = re.search(
        r"(\d{1,2})\.(\d{1,2})\.\([^)]*\)\s*[~∼-]\s*(\d{1,2})\.(\d{1,2})\.\([^)]*\)",
        text,
    )
    if explicit_range:
        title = clean_inline_text(text[: explicit_range.start()]) or "학사 일정"
        dates = list(
            iter_dates_between(
                school_date_for_month_day(academic_year, int(explicit_range.group(1)), int(explicit_range.group(2))),
                school_date_for_month_day(academic_year, int(explicit_range.group(3)), int(explicit_range.group(4))),
            )
        )
        return build_imported_events(title, text, dates, source_label="PDF 자동 추출")

    if text.startswith("(") and text.endswith(")") and ":" in text:
        day_expression, title = text[1:-1].split(":", 1)
        dates = parse_day_expression(day_expression, month, academic_year)
        return build_imported_events(clean_inline_text(title), text, dates, source_label="PDF 자동 추출")

    date_match = re.search(r"\(([^()]+)\)\s*$", text)
    if not date_match:
        return []

    title = clean_inline_text(text[: date_match.start()]) or "학사 일정"
    dates = parse_day_expression(date_match.group(1), month, academic_year)
    return build_imported_events(title, text, dates, source_label="PDF 자동 추출")


def build_imported_events(title: str, original_text: str, dates: list[date], source_label: str):
    description = f"불러오기: {source_label}\n원본 일정: {clean_inline_text(original_text)}"
    return [{"title": title, "description": description, "event_date": target_date} for target_date in dates]


def parse_day_expression(expression: str, month: int, academic_year: int):
    expr = clean_inline_text(expression)
    expr = expr.replace("～", "∼").replace("~", "∼")
    expr = re.sub(r",\s*\d{1,2}:\d{2}$", "", expr)

    date_matches = re.findall(r"(\d{1,2})\.(\d{1,2})", expr)
    if len(date_matches) >= 2 and "∼" in expr:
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
        range_match = re.fullmatch(r"(\d{1,2})\s*[∼-]\s*(\d{1,2})", token)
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
    return re.sub(r"\s+", " ", (value or "").replace("\u00a0", " ")).strip()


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
            import json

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
        item.creator_name = item.creator.name if getattr(item, "creator", None) else "알 수 없음"


def add_student_info(items):
    for item in items:
        student = item.student
        item.student_name = student.name if student else "알 수 없음"
        item.student_username = student.username if student else "-"


def get_meal_for_date(db: Session, target_date: date, force_refresh=False):
    cached = db.get(MealCache, target_date)
    if cached and not force_refresh:
        return cached.content

    settings = load_settings(db)
    office_code = settings.get("office_code", "").strip()
    school_code = settings.get("school_code", "").strip()
    api_key = get_neis_api_key()
    if not office_code or not school_code:
        return "관리자 페이지에서 교육청 코드와 학교 코드를 입력하면 급식을 자동으로 불러옵니다."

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
            import json

            payload = json.loads(response.read().decode("utf-8"))
        rows = payload.get("mealServiceDietInfo", [])
        meal_rows = rows[1].get("row", []) if len(rows) > 1 else []
        content = meal_rows[0]["DDISH_NM"].replace("<br/>", "\n") if meal_rows else "등록된 급식 정보가 없습니다."
    except (urllib.error.URLError, TimeoutError, ValueError, KeyError, IndexError, TypeError):
        return cached.content if cached else "급식 정보를 가져오지 못했습니다. 잠시 후 다시 시도해 주세요."

    if cached:
        cached.content = content
        cached.fetched_at = now()
    else:
        db.add(MealCache(meal_date=target_date, content=content, fetched_at=now()))
    db.commit()
    return content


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


def parse_month(month_str):
    try:
        return datetime.strptime(f"{month_str}-01", "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return date.today().replace(day=1)


def week_start_for(target_date: date):
    return target_date - timedelta(days=target_date.weekday())


def now():
    return datetime.now().replace(microsecond=0)


def get_neis_api_key():
    return os.getenv("NEIS_API_KEY", "").strip() or "sample"


def login_required(view):
    @wraps(view)
    def wrapped_view(*args, **kwargs):
        if g.user is None:
            return redirect(url_for("login"))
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
