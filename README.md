# SustainHub – updated deployment-ready project

A Flask + SQLite web application for sharing, exchanging, selling, and donating unused items, including direct donation requests to approved NGOs.

## What was updated

- Replaced the emoji-only plant on the home page with a custom SustainHub illustration showing books, clothing, electronics, toys, bags, household goods, and a recycling box; no large plant is used.
- Updated the Share an Item page message to: **“What you no longer need can become someone else’s new beginning.”**
- Added the supporting line: **“A small act of sharing can make a big difference.”**
- Kept the existing role-based User, NGO, and Admin flows and the direct-to-NGO donation workflow.
- Added Gunicorn and a `Procfile` for production hosting.
- Made the app initialize/migrate its SQLite schema when imported by a production WSGI server (the earlier script-only initialization can cause deployment failures).
- Added configurable persistent database and upload paths using environment variables.
- Added a Render deployment blueprint (`render.yaml`) with a persistent disk.

## Run locally on Windows

1. Extract the ZIP.
2. Open the folder where you extracted this ZIP in VS Code (it contains `app.py` and `requirements.txt`).
3. Open Terminal in that folder and run:

```powershell
py -m venv venv
.\venv\Scripts\Activate.ps1
py -m pip install -r requirements.txt
py app.py
```

4. Open `http://127.0.0.1:5000`.

If PowerShell blocks activation, run this once in the current terminal and activate again:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\venv\Scripts\Activate.ps1
```

## Admin account

The ZIP includes the project's SQLite database. If it already contains an admin account, use that account. Otherwise create an admin once:

```powershell
py app.py --create-admin
```

Then start the app with `py app.py`.

## Deploy on Render

1. Upload the extracted project folder to a GitHub repository.
2. In Render, choose **New → Blueprint** and connect that repository. Render reads `render.yaml`.
3. Wait for the build and deployment to finish.
4. Open the generated public URL and test registration, login, browsing, and item sharing.

The blueprint configures a persistent disk at `/var/data`, stores the SQLite database there, and stores NGO certificate uploads there. On first boot, the app copies the included `sustainhub.db` to the persistent disk if the disk database does not exist.

**Important:** SQLite data and uploaded certificates need persistent storage. If deploying to another platform, configure:
- `SUSTAINHUB_SECRET_KEY` to a long random secret value.
- `SUSTAINHUB_DATABASE` to a writable persistent file path.
- `SUSTAINHUB_UPLOAD_DIR` to a writable persistent directory.
- A start command of `gunicorn app:app --bind 0.0.0.0:$PORT --workers 2 --timeout 120`.

Do not use an ephemeral filesystem for the database or uploads; they can disappear when the hosting service restarts or redeploys. Keep a backup of the original database before replacing the deployed copy.

## Main pages

- Home: `/`
- Browse items: `/browse`
- User registration: `/register`
- User login: `/login?role=user`
- NGO registration: `/ngo/register`
- NGO login: `/login?role=ngo`
- Admin login: `/login?role=admin`
- Share an item: `/share-item` (user login required)
- User dashboard: `/dashboard`
- NGO dashboard: `/ngo/dashboard`
- Admin dashboard: `/admin`

## Direct NGO donation test

1. Log in as Admin and approve an NGO application.
2. Log in as a User and open **Share an item**.
3. Choose **Donate directly to an NGO**, select an approved NGO, and publish the item.
4. Log in to the approved NGO account. The donation request appears in its dashboard.
5. The NGO can accept or reject the request. The donor can see the updated status in their dashboard.

## About deployment errors

The code has been updated to address common Flask deployment causes: missing production server configuration, missing database initialization under Gunicorn, and non-persistent SQLite/upload paths. A hosting provider's logs are still needed to diagnose any remaining provider-specific HTTP 500 error. Do not share passwords, secret keys, or private user data when sharing logs.

## Project files

- `app.py` – Flask routes, authentication, database setup, and business logic.
- `templates/` – HTML pages.
- `static/style.css` – responsive styling.
- `static/sustainhub-community.png` – new home-page illustration.
- `sustainhub.db` – existing project database, migrated automatically on startup.
- `Procfile` and `render.yaml` – deployment configuration.
