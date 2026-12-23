# Leave Management System

A role-based Leave Management System developed using Django, Django REST Framework, MySQL, and jQuery. The application allows employees to submit and track leave requests, managers to review and manage requests, and administrators to oversee leave records and allocations.

## Features

### Employee
- Submit leave requests.
- View leave request history and status.
- Track allocated, used, and available leave balances.
- Request cancellation of approved leave.
- View leave-related information through the employee dashboard.

### Manager
- View leave requests submitted by assigned employees.
- Approve or reject leave requests.
- Review cancellation requests.
- Manage employee leave workflows.

### Administrator
- Manage users and employee profiles.
- Manage departments and roles.
- Configure leave types and annual leave allocations.
- Monitor leave balances and transaction history.

## Technology Stack

| Component | Technology |
|---|---|
| Backend | Python, Django 5.2 |
| REST API | Django REST Framework |
| Authentication | SimpleJWT |
| Database | MySQL |
| Frontend | HTML, CSS, JavaScript, jQuery |
| Database connectivity | mysqlclient |
| Environment configuration | python-dotenv |

## Prerequisites

Install the following before setting up the project:

- Python 3.11 or a compatible version supported by the dependencies.
- MySQL Server.
- Git.
- pip.

## Installation and Setup

### 1. Clone the repository

```bash
git clone YOUR_GITHUB_REPOSITORY_URL
cd leave-management-django
```

### 2. Create a virtual environment

```bash
python -m venv .venv
```

Activate it on Windows PowerShell:

```powershell
.\.venv\Scripts\Activate.ps1
```

For macOS/Linux:

```bash
source .venv/bin/activate
```

### 3. Install dependencies

```bash
pip install -r requirements.txt
```

### 4. Configure environment variables

Create a `.env` file in the project root directory, alongside `manage.py`.

Use `.env.example` as a reference for the required variables.

Generate a Django secret key using:

```bash
python -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())"
```

Copy the generated key and configure your `.env` file:

```env
DJANGO_SECRET_KEY=your_generated_secret_key
DJANGO_DEBUG=True
DJANGO_ALLOWED_HOSTS=localhost,127.0.0.1

DB_NAME=leave_management
DB_USER=your_mysql_username
DB_PASSWORD=your_mysql_password
DB_HOST=127.0.0.1
DB_PORT=3306

DJANGO_TIME_ZONE=Asia/Kolkata
```

Replace the database credentials with your own MySQL configuration.

**Important:** Never commit or share your actual `.env` file or secret key.

### 5. Create the MySQL database

Log in to MySQL and execute:

```sql
CREATE DATABASE leave_management
CHARACTER SET utf8mb4
COLLATE utf8mb4_unicode_ci;
```

Create a MySQL user and grant database permissions:

```sql
CREATE USER 'leave_app'@'localhost'
IDENTIFIED BY 'your_database_password';

GRANT ALL PRIVILEGES ON leave_management.*
TO 'leave_app'@'localhost';

FLUSH PRIVILEGES;
```

Make sure the username and password match the values configured in `.env`.

If you already have a MySQL user with the required permissions, you can use that instead.

### 6. Apply database migrations

Run:

```bash
python manage.py migrate
```

This creates the required database tables.

### 7. Create an administrator account

```bash
python manage.py createsuperuser
```

Follow the prompts to configure the administrator username, email, and password.

### 8. Start the development server

```bash
python manage.py runserver
```

The application will be available at:

`http://127.0.0.1:8000/`

Django Admin:

`http://127.0.0.1:8000/admin/`

## Running Tests

To execute the automated test suite:

```bash
python manage.py test
```

The project includes 48 automated tests covering application workflows and related functionality.

Note: Django creates a separate temporary test database. The configured MySQL user must have the necessary permissions to create and modify that database.

## Project Structure

```text
leave-management-django/
│
├── config/
│   ├── settings.py
│   ├── urls.py
│   ├── views.py
│   ├── asgi.py
│   └── wsgi.py
│
├── leaves/
│   ├── migrations/
│   ├── static/
│   │   └── leaves/
│   │       ├── css/
│   │       └── js/
│   ├── templates/
│   │   └── leaves/
│   ├── admin.py
│   ├── admin_views.py
│   ├── employee_views.py
│   ├── models.py
│   ├── permissions.py
│   ├── serializers.py
│   ├── services.py
│   ├── tests.py
│   └── urls.py
│
├── postman/
│   └── leave-management.postman_collection.json
│
├── .env.example
├── .gitignore
├── manage.py
├── project_requirements.md
├── requirements.txt
└── README.md
```

## API Testing

A Postman collection is included in the `postman/` directory for testing the available API endpoints.

Import `leave-management.postman_collection.json` into Postman and configure the required authentication details before sending requests.

## Security Notes

- Environment variables are used for sensitive configuration.
- Actual database credentials and Django secret keys should never be committed to version control.
- The `.env` file is excluded through `.gitignore`.
- Debug mode should be disabled in production.
- Production deployments should use appropriate allowed-host, HTTPS, and security configurations.

## License

This project is intended for educational and demonstration purposes. 

## Deployment Status

The application is currently not deployed and is provided through its GitHub source repository.

Deployment has not been completed because the project requires a MySQL database, and a suitable hosting environment with persistent MySQL support has not yet been configured.

The application can be set up and run locally by following the installation instructions above.
