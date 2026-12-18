# LIBRIX

LIBRIX is a responsive Flask, SQLAlchemy and MySQL smart library management application.

## Prerequisites

- Windows
- Python 3.13 or a compatible Python version
- MySQL Server 8
- MySQL Command Line Client
- Internet access for Bootstrap and Chart.js CDN assets

## Setup

### 1. Activate the virtual environment

```powershell
.\.venv\Scripts\Activate.ps1
```

If PowerShell blocks activation, either allow local scripts for the current user:

```powershell
Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
```

or run the virtual environment's Python directly.

### 2. Create the MySQL database and local application account

Open MySQL Command Line Client. The exact executable is:

```powershell
& "C:\Program Files\MySQL\MySQL Server 8.0\bin\mysql.exe" -u root -p
```

At the `mysql>` prompt, run:

```sql
CREATE DATABASE IF NOT EXISTS librix
  CHARACTER SET utf8mb4
  COLLATE utf8mb4_unicode_ci;

CREATE USER IF NOT EXISTS 'librix_user'@'localhost'
  IDENTIFIED BY 'replace-with-a-strong-password';

CREATE USER IF NOT EXISTS 'librix_user'@'127.0.0.1'
  IDENTIFIED BY 'replace-with-a-strong-password';

GRANT ALL PRIVILEGES ON librix.* TO 'librix_user'@'localhost';
GRANT ALL PRIVILEGES ON librix.* TO 'librix_user'@'127.0.0.1';
FLUSH PRIVILEGES;
EXIT;
```

Replace `replace-with-a-strong-password` in every SQL statement with the same strong password.

### 3. Configure LIBRIX

Edit `.env` and set the application database account:

```dotenv
MYSQL_HOST=127.0.0.1
MYSQL_PORT=3306
MYSQL_USER=librix_user
MYSQL_PASSWORD=the-password-you-chose
MYSQL_DATABASE=librix
```

Do not commit `.env`. `.env.example` contains placeholders only.

For a real secret key, generate a value and add it to `.env`:

```powershell
python -c "import secrets; print(secrets.token_hex(32))"
```

### 4. Apply migrations and start

```powershell
.\.venv\Scripts\python.exe -m flask db upgrade
python app.py
```

Or start with the virtual environment explicitly:

```powershell
.\.venv\Scripts\python.exe app.py
```

Open:

- `http://127.0.0.1:5000/`
- `http://127.0.0.1:5000/health`

The health endpoint must return HTTP 200 with `{"database":"connected","status":"healthy"}` before Phase 2 starts.

## Phase 2 database setup

The Phase 2 SQLAlchemy models are registered in `models.py`. Flask-Migrate stores the schema migration in `migrations/versions/`.

After changing database models, create and apply migrations with:

```powershell
.\.venv\Scripts\python.exe -m flask db migrate -m "describe_the_change"
.\.venv\Scripts\python.exe -m flask db upgrade
```

Check the applied migration and database health:

```powershell
.\.venv\Scripts\python.exe -m flask db current
.\.venv\Scripts\python.exe app.py
```

Then open `http://127.0.0.1:5000/health`. It must report:

```json
{"database":"connected","status":"healthy"}
```

## Phase 3 authentication

Create the first administrator only from the local Flask CLI:

```powershell
.\.venv\Scripts\python.exe -m flask create-admin
```

Login routes:

- Student: `http://127.0.0.1:5000/student/login`
- Admin: `http://127.0.0.1:5000/admin/login`

Run the authentication and privacy tests:

```powershell
.\.venv\Scripts\python.exe -m unittest -v test_auth_security.py
```

## Phase 4 student portal

Student routes include catalogue discovery, personal borrowing history, reservation queues, fines,
notifications, reading goals and progress, achievements, and database-driven recommendations.

Run the complete authentication and student portal test suites:

```powershell
.\.venv\Scripts\python.exe -m unittest -v test_auth_security.py test_phase4_student.py
```

## Phase 5 admin portal

The administrator portal includes:

- Real MySQL dashboard totals and Chart.js analytics
- Book, category, author, cover and inventory management
- Student editing, activation, borrowing limits and password resets
- Issue and return workflows
- Reservation queue processing and notifications
- Fine configuration and payment recording
- Announcements and targeted notifications
- CSV borrowing, inventory, student, fine and overdue reports
- Administrative activity logs

Run the complete authentication, student and admin suites:

```powershell
.\.venv\Scripts\python.exe -m unittest -v test_auth_security.py test_phase4_student.py test_phase5_admin.py
```

## Phase 6 smart features

The smart layer uses live MySQL records for:

- Weighted recommendations from interests, borrowing categories, popularity and availability
- Fair reservation queues and availability reassignment
- Reading goals, completion status, milestones and achievement badges
- Personal reading and preferred-category insights
- Repeat-safe due-soon and overdue notifications
- Real library popularity and category charts

Run the complete suite:

```powershell
.\.venv\Scripts\python.exe -m unittest -v test_auth_security.py test_phase4_student.py test_phase5_admin.py test_phase6_smart.py
```

## Phase 7 final verification

Phase 7 adds security headers, generic 400/404/500 pages, responsive CSS breakpoints,
Jinja template compilation checks, schema validation checks and overdue dashboard analytics.

Run discovery mode to execute every LIBRIX test module:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -v
```

Run the complete suite explicitly:

```powershell
.\.venv\Scripts\python.exe -m unittest -v test_auth_security.py test_phase4_student.py test_phase5_admin.py test_phase6_smart.py test_phase7_refinement.py
```

Check migration state:

```powershell
.\.venv\Scripts\python.exe -m flask db current
.\.venv\Scripts\python.exe -m flask db check
.\.venv\Scripts\python.exe -m flask db upgrade
```
