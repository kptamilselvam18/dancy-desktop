# DancY Desktop

Windows stock research workspace for NSE listings. Press / to search by company or ticker. Open Stock reviews for financial coverage, scores and filings. Use Screens for custom filters and My desk for saved research.

## Local setup

Use Python 3.14 on Windows x64. From the repository root run

    cd backend
    python -m pip install -r requirements.txt
    python manage.py migrate
    python manage.py sync_companies
    python manage.py refresh_snapshots TCS INFY
    python manage.py runserver 127.0.0.1:8000

Visit http://127.0.0.1:8000/ for browser development. Run python manage.py test from backend to check the app. Use python manage.py refresh_snapshots --all for a full refresh. This can take hours and depends on provider availability.

## Desktop window

The launcher expects Python at C:\Python314\python.exe and WebView2 assemblies from the 64-bit Office Power Query installation. For other installations adjust the paths in DancY.cs and build.ps1. Install the Edge WebView2 runtime and .NET Framework 4.x. After database setup, stop the development server, run .\build.ps1 from the project root in Windows PowerShell and open DancY.exe. Keep the app running for scheduled updates.

The database, browser profile, cached reports, credentials and compiled launcher stay local. Use only on localhost. Check dates and coverage before relying on data. Missing disclosures can leave customer shares and plans blank. Scores are research aids.

Based on [DancY](https://github.com/kptamilselvam18/dancy).
