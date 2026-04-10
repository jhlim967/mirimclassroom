import calendar
import json
import os
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta
from functools import wraps
from pathlib import Path

from flask import Flask, abort, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash


BASE_DIR = Path(__file__).resolve().parent.parent
DATA_PATH = BASE_DIR / "class_home_data.json"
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
    app.config["DATA_PATH"] = str(DATA_PATH)
    app.secret_key = os.getenv("SECRET_KEY", "class-home-secret")

    @app.template_filter("date_kor")
    def date_kor(value):
        if not value:
            return "-"
        return date.fromisoformat(value).strftime("%Y.%m.%d")

    @app.template_filter("datetime_kor")
    def datetime_kor(value):
        if not value:
            return "-"
        return datetime.fromisoformat(value).strftime("%Y.%m.%d %H:%M")

    @app.context_processor
    def inject_globals():
        settings = g.data.get("settings", {}) if hasattr(g, "data") else load_data()["settings"]
        return {
            "today": date.today(),
            "role_labels": ROLE_LABELS,
            "settings": settings,
        }

    @app.before_request
    def load_request_context():
        g.data = load_data()
        user_id = session.get("user_id")
        g.user = find_by_id(g.data["users"], user_id) if user_id else None

    with app.app_context():
        ensure_data_file()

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
            user = next((row for row in g.data["users"] if row["username"] == username), None)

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
        users = user_map(g.data)
        upcoming_events = sorted(
            [event for event in g.data["events"] if event["event_date"] >= date.today().isoformat()],
            key=lambda item: item["event_date"],
        )[:5]
        decorate_creator(upcoming_events, users)
        urgent_events = [event for event in upcoming_events if days_until(event["event_date"]) <= 14]

        recent_posts = sorted(g.data["employment_posts"], key=lambda item: item["created_at"], reverse=True)[:3]
        decorate_creator(recent_posts, users)

        announcements = sorted(g.data["announcements"], key=lambda item: item["created_at"], reverse=True)[:5]
        decorate_creator(announcements, users)

        current_week = week_start_for(date.today()).isoformat()
        penalties = [
            attach_creator_name(item, users)
            for item in sorted(g.data["penalties"], key=lambda row: row["created_at"], reverse=True)
            if item["week_start"] == current_week
        ]

        return render_template(
            "dashboard.html",
            upcoming_events=upcoming_events,
            urgent_events=urgent_events,
            recent_posts=recent_posts,
            announcements=announcements,
            penalties=penalties,
            portfolio_count=len(g.data["portfolios"]),
            student_portfolio_count=len(
                [item for item in g.data["portfolios"] if g.user and item["student_id"] == g.user["id"]]
            ),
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
            g.data["announcements"].append(
                {
                    "id": next_id(g.data["announcements"]),
                    "title": title,
                    "content": content,
                    "created_by": g.user["id"],
                    "created_at": now_iso(),
                }
            )
            save_data(g.data)
            flash("공지사항이 등록되었습니다.", "success")
        return redirect(url_for("dashboard"))

    @app.route("/announcements/<int:announcement_id>/delete", methods=["POST"])
    @login_required
    @roles_required("admin", "teacher")
    def delete_announcement(announcement_id):
        g.data["announcements"] = [item for item in g.data["announcements"] if item["id"] != announcement_id]
        save_data(g.data)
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
                g.data["events"].append(
                    {
                        "id": next_id(g.data["events"]),
                        "title": title,
                        "description": description,
                        "event_date": event_date,
                        "created_by": g.user["id"],
                        "created_at": now_iso(),
                    }
                )
                save_data(g.data)
                flash("학사 일정이 추가되었습니다.", "success")
                return redirect(url_for("schedule", month=month_date.strftime("%Y-%m")))

        users = user_map(g.data)
        month_events = [
            attach_creator_name(event, users)
            for event in sorted(g.data["events"], key=lambda item: item["event_date"])
            if event_in_month(event, month_date)
        ]
        upcoming = [
            attach_creator_name(event, users)
            for event in sorted(g.data["events"], key=lambda item: item["event_date"])
            if event["event_date"] >= date.today().isoformat()
        ][:8]

        last_day = date(month_date.year, month_date.month, calendar.monthrange(month_date.year, month_date.month)[1])
        return render_template(
            "schedule.html",
            month_date=month_date,
            month_grid=build_month_grid(month_date, month_events),
            events=month_events,
            upcoming=upcoming,
            prev_month=(month_date - timedelta(days=1)).replace(day=1),
            next_month=(last_day + timedelta(days=1)).replace(day=1),
            can_manage_schedule=has_role("admin", "teacher"),
        )

    @app.route("/schedule/<int:event_id>/delete", methods=["POST"])
    @login_required
    @roles_required("admin", "teacher")
    def delete_event(event_id):
        g.data["events"] = [item for item in g.data["events"] if item["id"] != event_id]
        save_data(g.data)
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
                g.data["employment_posts"].append(
                    {
                        "id": next_id(g.data["employment_posts"]),
                        "title": title,
                        "company": company,
                        "content": content,
                        "url": url,
                        "created_by": g.user["id"],
                        "created_at": now_iso(),
                    }
                )
                save_data(g.data)
                flash("취업 정보가 등록되었습니다.", "success")
                return redirect(url_for("employment"))

        posts = [attach_creator_name(item, user_map(g.data)) for item in sort_desc(g.data["employment_posts"], "created_at")]
        return render_template(
            "employment.html",
            posts=posts,
            can_manage_employment=has_role("admin", "career"),
        )

    @app.route("/employment/<int:post_id>/delete", methods=["POST"])
    @login_required
    @roles_required("admin", "career")
    def delete_employment(post_id):
        g.data["employment_posts"] = [item for item in g.data["employment_posts"] if item["id"] != post_id]
        save_data(g.data)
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
            meal_entries.append({"date": meal_date, "content": get_meal_for_date(meal_date, force_refresh)})

        return render_template(
            "meals.html",
            meal_entries=meal_entries,
            week_start=week_start,
            current_offset=offset,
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
                g.data["portfolios"].append(
                    {
                        "id": next_id(g.data["portfolios"]),
                        "student_id": g.user["id"],
                        "title": title,
                        "summary": summary,
                        "content": content,
                        "link": link,
                        "updated_at": now_iso(),
                    }
                )
                save_data(g.data)
                flash("포트폴리오가 등록되었습니다.", "success")
                return redirect(url_for("portfolios"))

        users = user_map(g.data)
        rows = sort_desc(g.data["portfolios"], "updated_at")
        if not has_role("admin", "teacher"):
            rows = [item for item in rows if item["student_id"] == g.user["id"]]
        portfolios_data = [attach_student_info(item, users) for item in rows]

        return render_template(
            "portfolios.html",
            portfolios=portfolios_data,
            can_submit_portfolio=has_role("student"),
            can_view_all=has_role("admin", "teacher"),
        )

    @app.route("/portfolios/<int:portfolio_id>/delete", methods=["POST"])
    @login_required
    def delete_portfolio(portfolio_id):
        portfolio = find_by_id(g.data["portfolios"], portfolio_id)
        if not portfolio:
            abort(404)
        if not (has_role("admin") or portfolio["student_id"] == g.user["id"]):
            abort(403)

        g.data["portfolios"] = [item for item in g.data["portfolios"] if item["id"] != portfolio_id]
        save_data(g.data)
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
                g.data["rules"].append(
                    {
                        "id": next_id(g.data["rules"]),
                        "content": content,
                        "position": max((item["position"] for item in g.data["rules"]), default=0) + 1,
                    }
                )
                save_data(g.data)
                flash("학급 규칙이 추가되었습니다.", "success")
                return redirect(url_for("rules"))

        return render_template(
            "rules.html",
            rules=sorted(g.data["rules"], key=lambda item: (item["position"], item["id"])),
            can_manage_rules=has_role("admin", "teacher"),
        )

    @app.route("/rules/<int:rule_id>/delete", methods=["POST"])
    @login_required
    @roles_required("admin", "teacher")
    def delete_rule(rule_id):
        g.data["rules"] = [item for item in g.data["rules"] if item["id"] != rule_id]
        save_data(g.data)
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
                g.data["penalties"].append(
                    {
                        "id": next_id(g.data["penalties"]),
                        "student_name": student_name,
                        "reason": reason,
                        "week_start": request.form["week_start"].strip() or current_week.isoformat(),
                        "created_by": g.user["id"],
                        "created_at": now_iso(),
                    }
                )
                save_data(g.data)
                flash("패널티 내역이 등록되었습니다.", "success")
                return redirect(url_for("penalties", offset=week_offset))

        users = user_map(g.data)
        penalty_rows = [
            attach_creator_name(item, users)
            for item in sort_desc(g.data["penalties"], "created_at")
            if item["week_start"] == current_week.isoformat()
        ]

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
        g.data["penalties"] = [item for item in g.data["penalties"] if item["id"] != penalty_id]
        save_data(g.data)
        flash("패널티 내역을 삭제했습니다.", "success")
        return redirect(url_for("penalties"))

    @app.route("/admin", methods=["GET", "POST"])
    @login_required
    @roles_required("admin")
    def admin():
        if request.method == "POST":
            form_type = request.form.get("form_type")
            if form_type == "settings":
                g.data["settings"].update(
                    {
                        "school_name": request.form["school_name"].strip() or "학급 운영 홈",
                        "class_name": request.form["class_name"].strip() or "3학년 1반",
                        "office_code": request.form["office_code"].strip(),
                        "school_code": request.form["school_code"].strip(),
                        "neis_api_key": request.form["neis_api_key"].strip(),
                    }
                )
                save_data(g.data)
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
                elif any(user["username"] == username for user in g.data["users"]):
                    flash("이미 사용 중인 아이디입니다.", "error")
                else:
                    g.data["users"].append(
                        {
                            "id": next_id(g.data["users"]),
                            "username": username,
                            "password_hash": generate_password_hash(password),
                            "name": name,
                            "role": role,
                            "created_at": now_iso(),
                        }
                    )
                    save_data(g.data)
                    flash("사용자를 추가했습니다.", "success")
            return redirect(url_for("admin"))

        return render_template(
            "admin.html",
            users=sorted(g.data["users"], key=lambda item: item["created_at"]),
            settings=g.data["settings"],
        )

    return app


def ensure_data_file():
    if DATA_PATH.exists():
        return
    save_data(seed_demo_data())


def load_data():
    ensure_data_file()
    return json.loads(DATA_PATH.read_text(encoding="utf-8"))


def save_data(data):
    DATA_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def seed_demo_data():
    now = now_iso()
    monday = week_start_for(date.today()).isoformat()
    users = [
        make_user(1, "admin", "admin1234", "관리자", "admin", now),
        make_user(2, "teacher", "teacher1234", "담임교사", "teacher", now),
        make_user(3, "career", "career1234", "취업담당", "career", now),
        make_user(4, "student1", "student1234", "김학생", "student", now),
        make_user(5, "student2", "student1234", "이학생", "student", now),
    ]
    today = date.today()

    return {
        "users": users,
        "events": [
            {"id": 1, "title": "중간고사", "description": "이번 달 중간고사 일정입니다.", "event_date": (today + timedelta(days=3)).isoformat(), "created_by": 1, "created_at": now},
            {"id": 2, "title": "이력서 클리닉", "description": "취업 준비 학생 대상 컨설팅", "event_date": (today + timedelta(days=8)).isoformat(), "created_by": 1, "created_at": now},
            {"id": 3, "title": "현장체험학습", "description": "학급 외부 활동", "event_date": (today + timedelta(days=15)).isoformat(), "created_by": 1, "created_at": now},
        ],
        "employment_posts": [
            {"id": 1, "title": "웹개발 인턴 모집", "company": "에이스테크", "content": "포트폴리오 제출 필수, HTML/CSS/JS 가능자 우대", "url": "https://example.com/jobs/web", "created_by": 3, "created_at": now},
            {"id": 2, "title": "UI 디자이너 채용", "company": "드림스튜디오", "content": "Figma 경험자 우대, 4월 말 서류 마감", "url": "https://example.com/jobs/design", "created_by": 3, "created_at": now},
        ],
        "portfolios": [
            {"id": 1, "student_id": 4, "title": "프론트엔드 포트폴리오", "summary": "반응형 웹 프로젝트 3종 정리", "content": "HTML, CSS, JavaScript 기반의 반응형 웹 페이지와 팀 프로젝트 기여 내용을 정리했습니다.", "link": "https://portfolio.example.com/student1", "updated_at": now}
        ],
        "rules": [
            {"id": 1, "content": "수업 시작 5분 전까지 착석하기", "position": 1},
            {"id": 2, "content": "과제 제출 기한 지키기", "position": 2},
            {"id": 3, "content": "서로 존중하는 언어 사용하기", "position": 3},
            {"id": 4, "content": "취업 준비 자료는 주 1회 이상 업데이트하기", "position": 4},
        ],
        "penalties": [
            {"id": 1, "student_name": "김학생", "reason": "지각 2회", "week_start": monday, "created_by": 1, "created_at": now},
            {"id": 2, "student_name": "이학생", "reason": "과제 미제출", "week_start": monday, "created_by": 1, "created_at": now},
        ],
        "announcements": [
            {"id": 1, "title": "이번 주 공지", "content": "포트폴리오 1차 점검이 금요일에 진행됩니다.", "created_by": 1, "created_at": now},
            {"id": 2, "title": "취업 정보 안내", "content": "새로운 인턴 공고가 올라왔으니 확인해 주세요.", "created_by": 1, "created_at": now},
        ],
        "settings": {"school_name": "학급 운영 홈", "class_name": "3학년 1반", "office_code": "", "school_code": "", "neis_api_key": ""},
        "meal_cache": {},
    }


def make_user(user_id, username, password, name, role, created_at):
    return {
        "id": user_id,
        "username": username,
        "password_hash": generate_password_hash(password),
        "name": name,
        "role": role,
        "created_at": created_at,
    }


def user_map(data):
    return {user["id"]: user for user in data["users"]}


def decorate_creator(items, users):
    for item in items:
        item["creator_name"] = users.get(item["created_by"], {}).get("name", "알 수 없음")


def attach_creator_name(item, users):
    copied = dict(item)
    copied["creator_name"] = users.get(item["created_by"], {}).get("name", "알 수 없음")
    return copied


def attach_student_info(item, users):
    copied = dict(item)
    student = users.get(item["student_id"], {})
    copied["student_name"] = student.get("name", "알 수 없음")
    copied["student_username"] = student.get("username", "-")
    return copied


def next_id(items):
    return max((item["id"] for item in items), default=0) + 1


def find_by_id(items, item_id):
    return next((item for item in items if item["id"] == item_id), None)


def sort_desc(items, key):
    return sorted(items, key=lambda item: item[key], reverse=True)


def event_in_month(event, month_date):
    target = date.fromisoformat(event["event_date"])
    return target.year == month_date.year and target.month == month_date.month


def get_meal_for_date(target_date, force_refresh=False):
    meal_key = target_date.isoformat()
    cached = g.data["meal_cache"].get(meal_key)
    if cached and not force_refresh:
        return cached["content"]

    settings = g.data["settings"]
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
            payload = json.loads(response.read().decode("utf-8"))
        rows = payload.get("mealServiceDietInfo", [])
        meal_rows = rows[1].get("row", []) if len(rows) > 1 else []
        content = meal_rows[0]["DDISH_NM"].replace("<br/>", "\n") if meal_rows else "등록된 급식 정보가 없습니다."
    except (urllib.error.URLError, TimeoutError, ValueError, KeyError, IndexError, TypeError):
        return cached["content"] if cached else "급식 정보를 가져오지 못했습니다. 잠시 후 다시 시도해 주세요."

    g.data["meal_cache"][meal_key] = {"content": content, "fetched_at": now_iso()}
    save_data(g.data)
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
