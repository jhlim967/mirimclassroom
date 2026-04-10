import calendar
import os
import sqlite3
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta
from functools import wraps
from pathlib import Path

from flask import (
    Flask,
    abort,
    flash,
    g,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash


BASE_DIR = Path(__file__).resolve().parent.parent
DATABASE_PATH = BASE_DIR / "class_home.db"
ROLE_LABELS = {
    "admin": "관리자",
    "teacher": "교사",
    "career": "취업 담당",
    "student": "학생",
}


def create_app():
    app = Flask(
        __name__,
        template_folder=str(BASE_DIR / "templates"),
        static_folder=str(BASE_DIR / "static"),
    )
    app.config["DATABASE"] = str(DATABASE_PATH)
    app.secret_key = os.getenv("SECRET_KEY", "class-home-secret")

    @app.template_filter("date_kor")
    def date_kor(value):
        if not value:
            return "-"
        parsed = date.fromisoformat(value)
        return parsed.strftime("%Y.%m.%d")

    @app.template_filter("datetime_kor")
    def datetime_kor(value):
        if not value:
            return "-"
        parsed = datetime.fromisoformat(value)
        return parsed.strftime("%Y.%m.%d %H:%M")

    @app.context_processor
    def inject_globals():
        settings = load_settings() if g.get("db") else {}
        return {
            "today": date.today(),
            "role_labels": ROLE_LABELS,
            "settings": settings,
        }

    @app.before_request
    def load_logged_in_user():
        get_db()
        user_id = session.get("user_id")
        g.user = query_one("SELECT * FROM users WHERE id = ?", (user_id,)) if user_id else None

    @app.teardown_appcontext
    def close_db(_error):
        db = g.pop("db", None)
        if db is not None:
            db.close()

    with app.app_context():
        init_db()

    @app.route("/")
    def index():
        if g.user:
            return redirect(url_for("dashboard"))
        return redirect(url_for("login"))

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if g.user:
            return redirect(url_for("dashboard"))

        if request.method == "POST":
            username = request.form["username"].strip()
            password = request.form["password"].strip()
            user = query_one("SELECT * FROM users WHERE username = ?", (username,))

            if not user or not check_password_hash(user["password_hash"], password):
                flash("아이디 또는 비밀번호가 맞지 않습니다.", "error")
            else:
                session.clear()
                session["user_id"] = user["id"]
                flash(f"{user['name']}님, 반갑습니다.", "success")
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
        upcoming_events = query_all(
            """
            SELECT events.*, users.name AS creator_name
            FROM events
            JOIN users ON users.id = events.created_by
            WHERE event_date >= ?
            ORDER BY event_date ASC
            LIMIT 5
            """,
            (date.today().isoformat(),),
        )
        urgent_events = [event for event in upcoming_events if days_until(event["event_date"]) <= 14]
        recent_posts = query_all(
            """
            SELECT employment_posts.*, users.name AS creator_name
            FROM employment_posts
            JOIN users ON users.id = employment_posts.created_by
            ORDER BY created_at DESC
            LIMIT 3
            """
        )
        announcements = query_all(
            """
            SELECT announcements.*, users.name AS creator_name
            FROM announcements
            JOIN users ON users.id = announcements.created_by
            ORDER BY created_at DESC
            LIMIT 5
            """
        )
        this_week = week_start_for(date.today()).isoformat()
        penalties = query_all(
            "SELECT * FROM penalties WHERE week_start = ? ORDER BY created_at DESC",
            (this_week,),
        )
        portfolio_count = query_one("SELECT COUNT(*) AS count FROM portfolios")["count"]
        student_portfolio_count = query_one(
            "SELECT COUNT(*) AS count FROM portfolios WHERE student_id = ?",
            (g.user["id"],),
        )["count"]

        return render_template(
            "dashboard.html",
            upcoming_events=upcoming_events,
            urgent_events=urgent_events,
            recent_posts=recent_posts,
            announcements=announcements,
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
            execute_db(
                """
                INSERT INTO announcements (title, content, created_by, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (title, content, g.user["id"], now_iso()),
            )
            flash("공지사항이 등록되었습니다.", "success")
        return redirect(url_for("dashboard"))

    @app.route("/announcements/<int:announcement_id>/delete", methods=["POST"])
    @login_required
    @roles_required("admin", "teacher")
    def delete_announcement(announcement_id):
        execute_db("DELETE FROM announcements WHERE id = ?", (announcement_id,))
        flash("공지사항을 삭제했습니다.", "success")
        return redirect(url_for("dashboard"))

    @app.route("/schedule", methods=["GET", "POST"])
    @login_required
    def schedule():
        selected_month = request.args.get("month")
        month_date = parse_month(selected_month) if selected_month else date.today().replace(day=1)

        if request.method == "POST":
            require_roles("admin", "teacher")
            title = request.form["title"].strip()
            event_date = request.form["event_date"].strip()
            description = request.form["description"].strip()

            if not title or not event_date:
                flash("일정 제목과 날짜는 필수입니다.", "error")
            else:
                execute_db(
                    """
                    INSERT INTO events (title, description, event_date, created_by, created_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (title, description, event_date, g.user["id"], now_iso()),
                )
                flash("학사 일정이 추가되었습니다.", "success")
                return redirect(url_for("schedule", month=month_date.strftime("%Y-%m")))

        start_day = month_date
        last_day = date(month_date.year, month_date.month, calendar.monthrange(month_date.year, month_date.month)[1])
        events = query_all(
            """
            SELECT events.*, users.name AS creator_name
            FROM events
            JOIN users ON users.id = events.created_by
            WHERE event_date BETWEEN ? AND ?
            ORDER BY event_date ASC
            """,
            (start_day.isoformat(), last_day.isoformat()),
        )
        upcoming = query_all(
            """
            SELECT events.*, users.name AS creator_name
            FROM events
            JOIN users ON users.id = events.created_by
            WHERE event_date >= ?
            ORDER BY event_date ASC
            LIMIT 8
            """,
            (date.today().isoformat(),),
        )
        month_grid = build_month_grid(month_date, events)
        prev_month = (month_date.replace(day=1) - timedelta(days=1)).replace(day=1)
        next_month = (last_day + timedelta(days=1)).replace(day=1)

        return render_template(
            "schedule.html",
            month_date=month_date,
            month_grid=month_grid,
            events=events,
            upcoming=upcoming,
            prev_month=prev_month,
            next_month=next_month,
            can_manage_schedule=has_role("admin", "teacher"),
        )

    @app.route("/schedule/<int:event_id>/delete", methods=["POST"])
    @login_required
    @roles_required("admin", "teacher")
    def delete_event(event_id):
        execute_db("DELETE FROM events WHERE id = ?", (event_id,))
        flash("일정을 삭제했습니다.", "success")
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
                execute_db(
                    """
                    INSERT INTO employment_posts (title, company, content, url, created_by, created_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (title, company, content, url, g.user["id"], now_iso()),
                )
                flash("취업 정보가 등록되었습니다.", "success")
                return redirect(url_for("employment"))

        posts = query_all(
            """
            SELECT employment_posts.*, users.name AS creator_name
            FROM employment_posts
            JOIN users ON users.id = employment_posts.created_by
            ORDER BY created_at DESC
            """
        )
        return render_template(
            "employment.html",
            posts=posts,
            can_manage_employment=has_role("admin", "career"),
        )

    @app.route("/employment/<int:post_id>/delete", methods=["POST"])
    @login_required
    @roles_required("admin", "career")
    def delete_employment(post_id):
        execute_db("DELETE FROM employment_posts WHERE id = ?", (post_id,))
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
            meal_entries.append(
                {
                    "date": meal_date,
                    "content": get_meal_for_date(meal_date, force_refresh=force_refresh),
                }
            )

        return render_template(
            "meals.html",
            meal_entries=meal_entries,
            week_start=week_start,
            prev_offset=offset - 1,
            next_offset=offset + 1,
            can_refresh_meals=has_role("admin", "teacher"),
        )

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
                execute_db(
                    """
                    INSERT INTO portfolios (student_id, title, summary, content, link, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (g.user["id"], title, summary, content, link, now_iso()),
                )
                flash("포트폴리오가 등록되었습니다.", "success")
                return redirect(url_for("portfolios"))

        if has_role("admin", "teacher"):
            rows = query_all(
                """
                SELECT portfolios.*, users.name AS student_name, users.username AS student_username
                FROM portfolios
                JOIN users ON users.id = portfolios.student_id
                ORDER BY updated_at DESC
                """
            )
        else:
            rows = query_all(
                """
                SELECT portfolios.*, users.name AS student_name, users.username AS student_username
                FROM portfolios
                JOIN users ON users.id = portfolios.student_id
                WHERE student_id = ?
                ORDER BY updated_at DESC
                """,
                (g.user["id"],),
            )

        return render_template(
            "portfolios.html",
            portfolios=rows,
            can_submit_portfolio=has_role("student"),
            can_view_all=has_role("admin", "teacher"),
        )

    @app.route("/portfolios/<int:portfolio_id>/delete", methods=["POST"])
    @login_required
    def delete_portfolio(portfolio_id):
        portfolio = query_one("SELECT * FROM portfolios WHERE id = ?", (portfolio_id,))
        if not portfolio:
            abort(404)
        if not (has_role("admin") or portfolio["student_id"] == g.user["id"]):
            abort(403)

        execute_db("DELETE FROM portfolios WHERE id = ?", (portfolio_id,))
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
                next_position = query_one("SELECT COALESCE(MAX(position), 0) + 1 AS next_position FROM rules")[
                    "next_position"
                ]
                execute_db(
                    "INSERT INTO rules (content, position) VALUES (?, ?)",
                    (content, next_position),
                )
                flash("학급 규칙이 추가되었습니다.", "success")
                return redirect(url_for("rules"))

        rule_rows = query_all("SELECT * FROM rules ORDER BY position ASC, id ASC")
        return render_template(
            "rules.html",
            rules=rule_rows,
            can_manage_rules=has_role("admin", "teacher"),
        )

    @app.route("/rules/<int:rule_id>/delete", methods=["POST"])
    @login_required
    @roles_required("admin", "teacher")
    def delete_rule(rule_id):
        execute_db("DELETE FROM rules WHERE id = ?", (rule_id,))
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
            week_start = request.form["week_start"].strip() or current_week.isoformat()

            if not student_name or not reason:
                flash("학생 이름과 사유를 입력해 주세요.", "error")
            else:
                execute_db(
                    """
                    INSERT INTO penalties (student_name, reason, week_start, created_by, created_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (student_name, reason, week_start, g.user["id"], now_iso()),
                )
                flash("패널티 내역이 등록되었습니다.", "success")
                return redirect(url_for("penalties", offset=week_offset))

        penalty_rows = query_all(
            """
            SELECT penalties.*, users.name AS creator_name
            FROM penalties
            JOIN users ON users.id = penalties.created_by
            WHERE week_start = ?
            ORDER BY created_at DESC
            """,
            (current_week.isoformat(),),
        )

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
        execute_db("DELETE FROM penalties WHERE id = ?", (penalty_id,))
        flash("패널티 내역을 삭제했습니다.", "success")
        return redirect(url_for("penalties"))

    @app.route("/admin", methods=["GET", "POST"])
    @login_required
    @roles_required("admin")
    def admin():
        if request.method == "POST":
            form_type = request.form.get("form_type")
            if form_type == "settings":
                save_setting("school_name", request.form["school_name"].strip() or "우리 반 관리 홈")
                save_setting("class_name", request.form["class_name"].strip() or "3학년 1반")
                save_setting("office_code", request.form["office_code"].strip())
                save_setting("school_code", request.form["school_code"].strip())
                save_setting("neis_api_key", request.form["neis_api_key"].strip())
                flash("관리자 설정을 저장했습니다.", "success")
            elif form_type == "user":
                username = request.form["username"].strip()
                password = request.form["password"].strip()
                name = request.form["name"].strip()
                role = request.form["role"].strip()
                if not username or not password or not name:
                    flash("사용자 정보가 부족합니다.", "error")
                elif role not in ROLE_LABELS:
                    flash("유효하지 않은 권한입니다.", "error")
                else:
                    try:
                        execute_db(
                            """
                            INSERT INTO users (username, password_hash, name, role, created_at)
                            VALUES (?, ?, ?, ?, ?)
                            """,
                            (username, generate_password_hash(password), name, role, now_iso()),
                        )
                        flash("사용자를 추가했습니다.", "success")
                    except sqlite3.IntegrityError:
                        flash("이미 사용 중인 아이디입니다.", "error")
            return redirect(url_for("admin"))

        users = query_all("SELECT * FROM users ORDER BY created_at ASC")
        settings = load_settings()
        return render_template("admin.html", users=users, settings=settings)

    return app


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DATABASE_PATH)
        g.db.row_factory = sqlite3.Row
    return g.db


def query_all(query, params=()):
    return get_db().execute(query, params).fetchall()


def query_one(query, params=()):
    return get_db().execute(query, params).fetchone()


def execute_db(query, params=()):
    db = get_db()
    db.execute(query, params)
    db.commit()


def init_db():
    db = get_db()
    schema_path = Path(__file__).with_name("schema.sql")
    db.executescript(schema_path.read_text(encoding="utf-8"))
    db.commit()

    if query_one("SELECT COUNT(*) AS count FROM users")["count"] == 0:
        seed_demo_data()


def seed_demo_data():
    now = now_iso()
    db = get_db()
    users = [
        ("admin", "admin1234", "관리자", "admin"),
        ("teacher", "teacher1234", "담임교사", "teacher"),
        ("career", "career1234", "취업담당", "career"),
        ("student1", "student1234", "김학생", "student"),
        ("student2", "student1234", "이학생", "student"),
    ]
    db.executemany(
        """
        INSERT INTO users (username, password_hash, name, role, created_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        [(username, generate_password_hash(password), name, role, now) for username, password, name, role in users],
    )

    admin_id = query_one("SELECT id FROM users WHERE username = 'admin'")["id"]
    career_id = query_one("SELECT id FROM users WHERE username = 'career'")["id"]
    student_id = query_one("SELECT id FROM users WHERE username = 'student1'")["id"]

    today = date.today()
    monday = week_start_for(today)
    events = [
        ("중간고사", "이번 달 중간고사 일정입니다.", (today + timedelta(days=3)).isoformat(), admin_id, now),
        ("이력서 클리닉", "취업 준비 학생 대상 컨설팅", (today + timedelta(days=8)).isoformat(), admin_id, now),
        ("현장체험학습", "학급 외부 활동", (today + timedelta(days=15)).isoformat(), admin_id, now),
    ]
    db.executemany(
        """
        INSERT INTO events (title, description, event_date, created_by, created_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        events,
    )

    db.executemany(
        """
        INSERT INTO employment_posts (title, company, content, url, created_by, created_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        [
            (
                "웹개발 인턴 모집",
                "에이스테크",
                "포트폴리오 제출 필수, HTML/CSS/JS 가능자 우대",
                "https://example.com/jobs/web",
                career_id,
                now,
            ),
            (
                "UI 디자이너 채용",
                "드림스튜디오",
                "Figma 경험자 우대, 4월 말 서류 마감",
                "https://example.com/jobs/design",
                career_id,
                now,
            ),
        ],
    )

    db.executemany(
        "INSERT INTO rules (content, position) VALUES (?, ?)",
        [
            ("수업 시작 5분 전까지 착석하기", 1),
            ("과제 제출 기한 지키기", 2),
            ("서로 존중하는 언어 사용하기", 3),
            ("취업 준비 자료는 주 1회 이상 업데이트하기", 4),
        ],
    )

    db.executemany(
        """
        INSERT INTO penalties (student_name, reason, week_start, created_by, created_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        [
            ("김학생", "지각 2회", monday.isoformat(), admin_id, now),
            ("이학생", "과제 미제출", monday.isoformat(), admin_id, now),
        ],
    )

    db.executemany(
        """
        INSERT INTO announcements (title, content, created_by, created_at)
        VALUES (?, ?, ?, ?)
        """,
        [
            ("이번 주 공지", "포트폴리오 1차 점검이 금요일에 진행됩니다.", admin_id, now),
            ("취업 정보 안내", "새로운 인턴 공고가 올라왔으니 확인해 주세요.", admin_id, now),
        ],
    )

    db.execute(
        """
        INSERT INTO portfolios (student_id, title, summary, content, link, updated_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            student_id,
            "프론트엔드 포트폴리오",
            "반응형 웹 프로젝트 3종 정리",
            "HTML, CSS, JavaScript 기반의 반응형 웹 페이지와 팀 프로젝트 기여 내용을 정리했습니다.",
            "https://portfolio.example.com/student1",
            now,
        ),
    )

    defaults = {
        "school_name": "학급 운영 홈",
        "class_name": "3학년 1반",
        "office_code": "",
        "school_code": "",
        "neis_api_key": "",
    }
    db.executemany(
        "INSERT INTO settings (key, value) VALUES (?, ?)",
        list(defaults.items()),
    )
    db.commit()


def load_settings():
    rows = query_all("SELECT key, value FROM settings")
    return {row["key"]: row["value"] for row in rows}


def save_setting(key, value):
    get_db().execute(
        """
        INSERT INTO settings (key, value) VALUES (?, ?)
        ON CONFLICT(key) DO UPDATE SET value = excluded.value
        """,
        (key, value),
    )
    get_db().commit()


def get_meal_for_date(target_date, force_refresh=False):
    cached = query_one("SELECT * FROM meal_cache WHERE meal_date = ?", (target_date.isoformat(),))
    if cached and not force_refresh:
        return cached["content"]

    settings = load_settings()
    office_code = settings.get("office_code", "").strip()
    school_code = settings.get("school_code", "").strip()
    api_key = settings.get("neis_api_key", "").strip() or "sample"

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
            payload = response.read().decode("utf-8")
    except (urllib.error.URLError, TimeoutError):
        return cached["content"] if cached else "급식 정보를 가져오지 못했습니다. 잠시 후 다시 시도해 주세요."

    try:
        import json

        data = json.loads(payload)
        rows = data.get("mealServiceDietInfo", [])
        meal_rows = rows[1].get("row", []) if len(rows) > 1 else []
        content = meal_rows[0]["DDISH_NM"].replace("<br/>", "\n") if meal_rows else "등록된 급식 정보가 없습니다."
    except (ValueError, KeyError, IndexError, TypeError):
        content = "급식 응답 형식을 해석하지 못했습니다."

    get_db().execute(
        """
        INSERT INTO meal_cache (meal_date, content, fetched_at)
        VALUES (?, ?, ?)
        ON CONFLICT(meal_date) DO UPDATE SET content = excluded.content, fetched_at = excluded.fetched_at
        """,
        (target_date.isoformat(), content, now_iso()),
    )
    get_db().commit()
    return content


def build_month_grid(month_date, events):
    cal = calendar.Calendar(firstweekday=6)
    events_by_day = {}
    for event in events:
        events_by_day.setdefault(event["event_date"], []).append(event)

    rows = []
    for week in cal.monthdatescalendar(month_date.year, month_date.month):
        rows.append(
            [
                {
                    "date": day,
                    "in_month": day.month == month_date.month,
                    "events": events_by_day.get(day.isoformat(), []),
                    "is_today": day == date.today(),
                    "is_upcoming": day >= date.today() and day <= date.today() + timedelta(days=14),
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


def week_start_for(target_date):
    return target_date - timedelta(days=target_date.weekday())


def now_iso():
    return datetime.now().replace(microsecond=0).isoformat()


def days_until(iso_date):
    return (date.fromisoformat(iso_date) - date.today()).days


def login_required(view):
    @wraps(view)
    def wrapped_view(*args, **kwargs):
        if g.user is None:
            return redirect(url_for("login"))
        return view(*args, **kwargs)

    return wrapped_view


def has_role(*roles):
    return bool(g.user and g.user["role"] in roles)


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
