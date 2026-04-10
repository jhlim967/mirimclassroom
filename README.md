# 학급 운영 홈페이지

학급 운영에 필요한 기능을 한 화면에서 관리할 수 있는 Flask 기반 웹앱입니다.

## 포함 기능

- 학사 일정 달력과 임박 일정 강조
- 학사일정 PDF 자동 추출 또는 NEIS 학사일정 불러오기
- 취업 정보 게시판
- 수동 과제 게시판
- 급식 조회
- 포트폴리오 권한 분리
- 학급 규칙 공개
- 주간 패널티 현황
- 공지사항 대시보드
- 관리자용 사용자 및 학교 설정 페이지

## DB 구성

앱은 `DATABASE_URL` 환경 변수를 우선 사용합니다.

- 외부 DB 권장: `PostgreSQL`
- 로컬 개발 fallback: `SQLite` (`%LOCALAPPDATA%\class_home_app\class_home.db`)

예시:

```powershell
$env:DATABASE_URL="postgresql+psycopg://class_user:class_pass@db.example.com:5432/class_home"
py main.py
```

`DATABASE_URL`을 넣지 않으면 자동으로 로컬 SQLite를 사용합니다.

## 실행 방법

프로젝트 루트의 `.env` 파일을 자동으로 읽습니다.

```env
DATABASE_URL=
NEIS_API_KEY=발급받은키
SECRET_KEY=아무추측어려운문자열
```

```bash
py -m pip install -r requirements.txt
py main.py
```

브라우저에서 `http://127.0.0.1:5000`으로 접속하면 됩니다.

## 기본 계정

- 관리자: `admin / admin1234`
- 교사: `teacher / teacher1234`
- 취업 담당: `career / career1234`
- 학생: `student1 / student1234`

앱이 처음 실행되면 테이블 생성 후 위 기본 계정과 샘플 데이터가 자동 입력됩니다.

## 급식 연동

관리자 페이지에서 아래 값을 입력하면 NEIS 급식 API를 통해 주간 식단을 불러옵니다.

- 교육청 코드
- 학교 코드

NEIS API 키는 관리자 페이지가 아니라 `.env` 또는 서버 환경변수 `NEIS_API_KEY`에서 읽습니다.

예시:

```powershell
NEIS_API_KEY=발급받은키
```

`NEIS_API_KEY`가 없으면 기본적으로 `sample` 키를 사용합니다.
다만 `sample` 키는 샘플 결과만 제공하므로 학교 검색에서 실제 학교가 누락될 수 있습니다. 정확한 검색을 위해서는 발급받은 NEIS 인증키를 환경변수로 넣어 주세요.

배포 환경에서는 `.env` 대신 배포 플랫폼의 환경변수 설정 화면에 같은 키 이름으로 넣으면 됩니다.

## 학사 일정 불러오기

관리자 페이지에서 학사일정 불러오기 방식을 선택할 수 있습니다.

- `PDF 자동 추출`: 학사일정 PDF를 업로드하면 일정이 자동으로 정리되어 달력에 등록됩니다.
- `NEIS 학사일정 API`: 저장된 교육청 코드와 학교 코드를 기준으로 기간별 학사일정을 불러옵니다.

불러온 일정은 `학사 일정` 화면의 `이번 달 일정` 목록에서 교사와 관리자가 바로 수정하거나 삭제할 수 있습니다.

## 과제 관리

사이드바의 `과제 관리` 메뉴에서 관리자와 교사가 과제를 직접 등록할 수 있습니다.
학생은 같은 화면에서 과제 내용과 마감 일시를 확인할 수 있습니다.
